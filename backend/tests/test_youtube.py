import subprocess
from pathlib import Path

import pytest

from app.youtube import (
    REFUSED_MESSAGE,
    DownloadError,
    YtDlpDownloader,
    best_height,
    describe_failure,
    ensure_h264,
    import_video,
    is_supported_url,
    piece_options,
    ydl_options,
)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=jNQXAC9IVRw",
        "https://youtube.com/watch?v=jNQXAC9IVRw&t=10",
        "https://m.youtube.com/watch?v=jNQXAC9IVRw",
        "https://youtu.be/jNQXAC9IVRw",
        "https://www.youtube.com/shorts/abc123",
        "  https://youtu.be/jNQXAC9IVRw  ",
        "https://www.instagram.com/reels/DdopaeZj718/",
        "https://instagram.com/reel/DdopaeZj718/?igsh=abc",
        "https://www.instagram.com/p/DdopaeZj718/",
    ],
)
def test_accepts_youtube_and_instagram_links(url: str) -> None:
    assert is_supported_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "",
        "youtube.com/watch?v=x",
        "ftp://youtube.com/watch?v=x",
        "https://example.com/watch?v=x",
        "https://youtube.com.evil.com/watch?v=x",
        "http://localhost:8000/api/health",
        "https://instagram.com.evil.com/reel/x",
    ],
)
def test_rejects_other_links(url: str) -> None:
    assert not is_supported_url(url)


def test_video_options_prefer_h264_mp4_up_to_1080p(tmp_path: Path) -> None:
    options = ydl_options("video", tmp_path / "job.mp4", lambda _: None)
    assert options["outtmpl"] == str(tmp_path / "job.%(ext)s")
    assert options["merge_output_format"] == "mp4"
    assert options["format_sort"] == ["res:1080", "vcodec:h264", "acodec:m4a"]
    assert options["noplaylist"] is True
    assert options["postprocessors"] == [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}]


def test_piece_options_take_only_the_range_in_the_best_quality(tmp_path: Path) -> None:
    options = piece_options(tmp_path / "piece.mp4", 99.0, 131.5)

    assert options["format"] == "bv*[height<=2160]+ba/b[height<=2160]/b"
    assert options["format_sort"] == ["res:2160", "acodec:m4a"]
    assert options["force_keyframes_at_cuts"] is True
    assert list(options["download_ranges"]({}, None)) == [{"start_time": 99.0, "end_time": 131.5}]


@pytest.mark.parametrize(
    ("formats", "height"),
    [
        ([{"height": 1080, "vcodec": "avc1"}, {"height": 2160, "vcodec": "vp9"}], 2160),
        ([{"height": 4320, "vcodec": "av01"}], 2160),
        ([{"height": 720, "vcodec": "avc1"}, {"vcodec": "none", "acodec": "mp4a"}], 720),
        ([{"vcodec": "none"}], None),
        ([], None),
    ],
)
def test_best_height_is_the_sharpest_video_we_would_take(
    formats: list[dict[str, object]], height: int | None
) -> None:
    assert best_height({"formats": formats}) == height


def test_audio_options_extract_m4a(tmp_path: Path) -> None:
    options = ydl_options("audio", tmp_path / "job.m4a", lambda _: None)
    assert options["format"] == "bestaudio/best"
    assert options["postprocessors"] == [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}]


def test_progress_hook_reports_fraction(tmp_path: Path) -> None:
    seen: list[float] = []
    options = ydl_options("video", tmp_path / "job.mp4", seen.append)
    [hook] = options["progress_hooks"]
    hook({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 200})
    hook({"status": "downloading", "downloaded_bytes": 10, "total_bytes_estimate": 20})
    hook({"status": "downloading", "downloaded_bytes": 10})
    assert seen == [0.25, 0.5]


def test_downloader_reports_failure(tmp_path: Path) -> None:
    with pytest.raises(DownloadError, match="Не удалось скачать"):
        YtDlpDownloader().download(
            "https://www.youtube.com/watch?v=", "video", tmp_path / "job.mp4", lambda _: None
        )


@pytest.mark.slow
def test_downloads_real_video(tmp_path: Path) -> None:
    target = tmp_path / "job.mp4"
    title = YtDlpDownloader().download(
        "https://www.youtube.com/watch?v=jNQXAC9IVRw", "video", target, lambda _: None
    )
    assert title == "Me at the zoo"
    codec = subprocess.run(
        [
            *("ffprobe", "-v", "error", "-select_streams", "v:0"),
            *("-show_entries", "stream=codec_name", "-of", "csv=p=0", str(target)),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert codec == "h264"


def make_video(target: Path, codec: str) -> Path:
    subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=d=1:s=320x568"),
            *("-f", "lavfi", "-i", "sine=d=1", "-c:v", codec, "-c:a", "aac", str(target)),
        ],
        check=True,
    )
    return target


def codecs(path: Path) -> list[str]:
    return subprocess.run(
        [
            *("ffprobe", "-v", "error", "-show_entries", "stream=codec_name"),
            *("-of", "csv=p=0", str(path)),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()


def test_ensure_h264_converts_vp9_so_quicktime_opens_it(tmp_path: Path) -> None:
    video = make_video(tmp_path / "job.mp4", "libvpx-vp9")
    ensure_h264(video)
    assert codecs(video) == ["h264", "aac"]
    assert [p.name for p in tmp_path.iterdir()] == ["job.mp4"]


def test_ensure_h264_leaves_h264_untouched(tmp_path: Path) -> None:
    video = make_video(tmp_path / "job.mp4", "libx264")
    before = video.stat().st_mtime_ns
    ensure_h264(video)
    assert video.stat().st_mtime_ns == before


def test_options_let_youtube_run_javascript(tmp_path: Path) -> None:
    options = ydl_options("video", tmp_path / "out.mp4", lambda _: None)
    assert options["js_runtimes"] == {"deno": {}, "node": {}, "bun": {}}


@pytest.mark.parametrize(
    "reason",
    [
        "ERROR: [youtube] abc: Sign in to confirm you’re not a bot. Use --cookies",
        "ERROR: unable to download video data: HTTP Error 403: Forbidden",
    ],
)
def test_explains_when_the_site_refuses_the_server(reason: str) -> None:
    assert describe_failure(reason) == REFUSED_MESSAGE


def test_keeps_the_reason_of_other_failures() -> None:
    assert describe_failure("Private video") == "Не удалось скачать видео: Private video"


def test_import_video_converts_only_when_needed(tmp_path: Path) -> None:
    for codec in ("libx264", "libvpx-vp9"):
        source = make_video(tmp_path / f"{codec}.mkv", codec)
        target = tmp_path / f"{codec}.mp4"
        import_video(source, target)
        assert codecs(target) == ["h264", "aac"]
