import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from app.schemas import DownloadMode

YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com"}
VIDEO_SORT = ["res:1080", "vcodec:h264", "acodec:m4a"]

Progress = Callable[[float], None]


H264_ARGS = ("-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p")
COPY_ARGS = ("-c:v", "copy")
AAC_ARGS = ("-c:a", "aac", "-b:a", "192k")
UNREADABLE_VIDEO_MESSAGE = "Не удалось прочитать видео из файла. Попробуй mp4 или mov"
REFUSALS = ("not a bot", "HTTP Error 403")
REFUSED_MESSAGE = (
    "Сайт с видео не дал его скачать. Попробуй другую ссылку или скачай видео на своем компьютере"
)


def describe_failure(reason: str) -> str:
    if any(refusal in reason for refusal in REFUSALS):
        return REFUSED_MESSAGE
    return f"Не удалось скачать видео: {reason}"


class DownloadError(Exception):
    pass


class Downloader(Protocol):
    def download(self, url: str, mode: DownloadMode, target: Path, progress: Progress) -> str: ...


def is_supported_url(url: str) -> bool:
    parts = urlsplit(url.strip())
    hosts = YOUTUBE_HOSTS | INSTAGRAM_HOSTS
    return parts.scheme in {"http", "https"} and parts.hostname in hosts


def _hook(progress: Progress) -> Callable[[dict[str, Any]], None]:
    def report(status: dict[str, Any]) -> None:
        total = status.get("total_bytes") or status.get("total_bytes_estimate")
        if status.get("status") == "downloading" and total:
            progress(status.get("downloaded_bytes", 0) / total)

    return report


def ydl_options(mode: DownloadMode, target: Path, progress: Progress) -> dict[str, Any]:
    options: dict[str, Any] = {
        "outtmpl": str(target.with_suffix(".%(ext)s")),
        "noplaylist": True,
        "js_runtimes": {"deno": {}, "node": {}, "bun": {}},
        "quiet": True,
        "noprogress": True,
        "progress_hooks": [_hook(progress)],
    }
    if mode == "audio":
        options["format"] = "bestaudio/best"
        options["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}]
    else:
        options["format"] = "bv*[height<=1080]+ba/b[height<=1080]/b"
        options["format_sort"] = VIDEO_SORT
        options["merge_output_format"] = "mp4"
        options["postprocessors"] = [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}]
    return options


def _video_codec(video: Path) -> str:
    return subprocess.run(
        [
            *("ffprobe", "-v", "error", "-select_streams", "v:0"),
            *("-show_entries", "stream=codec_name", "-of", "csv=p=0", str(video)),
        ],
        capture_output=True,
        text=True,
    ).stdout.strip()


def _convert(
    video: Path, target: Path, video_args: tuple[str, ...], sound: Path | None = None
) -> bool:
    sound_args = ("-map", "1:a:0", "-c:a", "copy") if sound else ("-map", "0:a:0?", *AAC_ARGS)
    result = subprocess.run(
        [
            *("ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(video)),
            *(("-i", str(sound)) if sound else ()),
            *("-map", "0:v:0", *video_args, *sound_args),
            *("-movflags", "+faststart", str(target)),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        target.unlink(missing_ok=True)
    return result.returncode == 0


def ensure_h264(video: Path) -> None:
    if _video_codec(video) in ("h264", ""):
        return
    converted = video.with_name(f"{video.stem}.h264{video.suffix}")
    if not _convert(video, converted, H264_ARGS):
        raise DownloadError("Не удалось перевести видео в формат h264")
    converted.replace(video)


def import_video(source: Path, target: Path, sound: Path | None = None) -> None:
    codec = _video_codec(source)
    video_args = COPY_ARGS if codec == "h264" else H264_ARGS
    if not codec or not _convert(source, target, video_args, sound):
        raise DownloadError(UNREADABLE_VIDEO_MESSAGE)


class YtDlpDownloader:
    def download(self, url: str, mode: DownloadMode, target: Path, progress: Progress) -> str:
        from yt_dlp import YoutubeDL
        from yt_dlp.utils import YoutubeDLError

        try:
            with YoutubeDL(ydl_options(mode, target, progress)) as ydl:
                info = ydl.extract_info(url, download=True)
        except YoutubeDLError as exc:
            raise DownloadError(describe_failure(str(exc))) from exc
        if not target.exists():
            raise DownloadError("Не удалось скачать видео: файл не появился")
        if mode == "video":
            ensure_h264(target)
        return str((info or {}).get("title") or "video")
