import json
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.analytics import GoogleAnalytics
from app.cleanup import probe_duration
from app.config import Settings
from app.diarization import SpeakerTurn
from app.jobs import ENGLISH_ONLY_MESSAGE, JobStore
from app.main import create_app
from app.schemas import Job, Segment
from app.tts import SAMPLE_TEXT, SpeechError
from tests.conftest import (
    RENDER_FFMPEG,
    FakeDiarizer,
    FakeDownloader,
    FakeFaceDetector,
    FakePublisher,
    FakeSpeaker,
    FakeTextDetector,
    FakeTranscriber,
    FakeTranslator,
    GrayInpainter,
    MakeMedia,
    QuarterSeparator,
    requires_libass,
)

SEGMENTS = [Segment(start=0, end=1, text="hi"), Segment(start=1, end=2.5, text="there")]


def make_client(
    tmp_path: Path,
    transcriber: FakeTranscriber,
    diarizer: FakeDiarizer | None = None,
    translator: FakeTranslator | None = None,
    speaker: FakeSpeaker | None = None,
    downloader: FakeDownloader | None = None,
    text_detector: FakeTextDetector | None = None,
    inpainter: GrayInpainter | None = None,
    store: JobStore | None = None,
    publisher: FakePublisher | None = None,
    analytics: GoogleAnalytics | None = None,
    separator: QuarterSeparator | None = None,
    face_detector: FakeFaceDetector | None = None,
    **overrides: Any,
) -> TestClient:
    settings = Settings(_env_file=None, work_dir=tmp_path / "work", **overrides)  # type: ignore[call-arg]
    app = create_app(
        settings,
        transcriber,
        diarizer,
        translator or FakeTranslator(),
        speaker or FakeSpeaker(),
        downloader or FakeDownloader(),
        {"vision": text_detector or FakeTextDetector(), "rapid": FakeTextDetector("Rapid")},
        inpainter or GrayInpainter(),
        store=store,
        publisher=publisher,
        analytics=analytics,
        separator=separator or QuarterSeparator(),
        face_detector=face_detector or FakeFaceDetector(),
    )
    return TestClient(app)


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with make_client(tmp_path, FakeTranscriber(SEGMENTS, detected="hy")) as test_client:
        yield test_client


def wait_for_status(client: TestClient, job_id: str, statuses: set[str]) -> dict[str, Any]:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        job: dict[str, Any] = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in statuses:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} never reached {statuses}")


def post_media(
    client: TestClient, media: Path, name: str, language: str = "auto", diarize: str = "true"
) -> Any:
    return client.post(
        "/api/jobs",
        files={"file": (name, media.read_bytes())},
        data={"language": language, "diarize": diarize},
    )


def test_create_job_and_get_result(client: TestClient, make_media: MakeMedia) -> None:
    response = post_media(client, make_media("v.mp4"), "IMG_1769.MOV", "hy")
    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    assert response.json()["language"] == "hy"

    job = wait_for_status(client, response.json()["id"], {"done", "failed"})
    assert job["status"] == "done"
    assert job["text"] == "hi\nthere"
    assert job["detected_language"] == "hy"
    assert job["progress"] == 1.0


def test_diarize_flag_labels_speakers(tmp_path: Path, make_media: MakeMedia) -> None:
    turns = [
        SpeakerTurn(start=0, end=1, speaker="SPEAKER_00"),
        SpeakerTurn(start=1, end=3, speaker="SPEAKER_01"),
    ]
    with make_client(tmp_path, FakeTranscriber(SEGMENTS), FakeDiarizer(turns)) as client:
        diarized = post_media(client, make_media("v.mp4"), "v.mp4", diarize="true").json()
        plain = post_media(client, make_media("w.mp4"), "w.mp4", diarize="false").json()
        assert diarized["diarize"] is True
        assert plain["diarize"] is False

        done = wait_for_status(client, diarized["id"], {"done"})
        assert [s["speaker"] for s in done["segments"]] == [1, 2]
        srt = client.get(f"/api/jobs/{diarized['id']}/srt").text
        assert "Спикер 2: there" in srt

        undiarized = wait_for_status(client, plain["id"], {"done"})
        assert [s["speaker"] for s in undiarized["segments"]] == [None, None]


def test_diarize_is_false_when_server_has_no_diarizer(
    client: TestClient, make_media: MakeMedia
) -> None:
    job = post_media(client, make_media("v.mp4"), "v.mp4", diarize="true").json()
    assert job["diarize"] is False


def test_translation_is_returned_and_exported(client: TestClient, make_media: MakeMedia) -> None:
    created = client.post(
        "/api/jobs",
        files={"file": ("v.mp4", make_media("v.mp4").read_bytes())},
        data={"translate_to": "ru"},
    ).json()
    assert created["translate_to"] == "ru"
    job = wait_for_status(client, created["id"], {"done"})
    assert [s["translation"] for s in job["segments"]] == ["[en>ru] hi", "[en>ru] there"]

    translated = client.get(f"/api/jobs/{job['id']}/txt").text
    original = client.get(f"/api/jobs/{job['id']}/txt", params={"original": "true"}).text
    assert translated == "[en>ru] hi\n[en>ru] there\n"
    assert original == "hi\nthere\n"
    srt = client.get(f"/api/jobs/{job['id']}/srt")
    assert "[en>ru] hi" in srt.text
    assert f'filename="{job["id"]}.ru.srt"' in srt.headers["content-disposition"]


def test_invalid_translation_language_returns_422(client: TestClient) -> None:
    response = client.post(
        "/api/jobs", files={"file": ("a.mp4", b"x")}, data={"translate_to": "de"}
    )
    assert response.status_code == 422


def test_download_srt_and_txt(client: TestClient, make_media: MakeMedia) -> None:
    job_id = post_media(client, make_media("v.mp4"), "v.mp4").json()["id"]
    wait_for_status(client, job_id, {"done"})

    srt = client.get(f"/api/jobs/{job_id}/srt")
    assert srt.status_code == 200
    assert "1\n00:00:00,000 --> 00:00:01,000\nhi\n" in srt.text
    assert f'filename="{job_id}.srt"' in srt.headers["content-disposition"]
    assert "attachment" in srt.headers["content-disposition"]

    txt = client.get(f"/api/jobs/{job_id}/txt")
    assert txt.text == "hi\nthere\n"
    assert txt.headers["content-type"].startswith("text/plain")


def test_failed_job_reports_error(client: TestClient) -> None:
    response = client.post("/api/jobs", files={"file": ("bad.mp4", b"junk")})
    job = wait_for_status(client, response.json()["id"], {"done", "failed"})
    assert job["status"] == "failed"
    assert job["error"] == "Не удалось извлечь звук из файла"


def test_unknown_job_returns_404(client: TestClient) -> None:
    assert client.get("/api/jobs/missing").status_code == 404
    assert client.get("/api/jobs/missing/srt").status_code == 404


def test_download_before_done_returns_409(tmp_path: Path, make_media: MakeMedia) -> None:
    gate = threading.Event()
    with make_client(tmp_path, FakeTranscriber(SEGMENTS, gate=gate)) as client:
        job_id = post_media(client, make_media("v.mp4"), "v.mp4").json()["id"]
        wait_for_status(client, job_id, {"processing"})
        assert client.get(f"/api/jobs/{job_id}/srt").status_code == 409
        gate.set()
        wait_for_status(client, job_id, {"done"})


def test_unsupported_extension_returns_415(client: TestClient) -> None:
    response = client.post("/api/jobs", files={"file": ("doc.pdf", b"x")})
    assert response.status_code == 415
    assert "mp4" in response.json()["detail"]


def test_too_large_upload_returns_413(tmp_path: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([]), max_upload_mb=1) as client:
        payload = b"x" * (1024 * 1024 + 1)
        response = client.post("/api/jobs", files={"file": ("big.mp4", payload)})
        assert response.status_code == 413
        assert list((tmp_path / "work").iterdir()) == []


def test_startup_removes_leftover_files(tmp_path: Path) -> None:
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    (work_dir / "stale.mp4").write_bytes(b"old upload")
    with make_client(tmp_path, FakeTranscriber([])):
        assert list(work_dir.iterdir()) == []


def test_oversized_content_length_rejected_before_reading_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail_if_called(*args: object) -> Path:
        raise AssertionError("upload body should not be processed")

    monkeypatch.setattr("app.api.save_upload", fail_if_called)
    with make_client(tmp_path, FakeTranscriber([]), max_upload_mb=1) as client:
        payload = b"x" * (3 * 1024 * 1024)
        response = client.post("/api/jobs", files={"file": ("big.mp4", payload)})
        assert response.status_code == 413
        assert response.json()["detail"] == "Файл больше 1 МБ"


def test_invalid_language_returns_422(client: TestClient) -> None:
    response = client.post("/api/jobs", files={"file": ("a.mp4", b"x")}, data={"language": "de"})
    assert response.status_code == 422


def test_health(client: TestClient) -> None:
    assert client.get("/api/health").json() == {"status": "ok"}


def test_serves_frontend_when_dist_configured(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<h1>app</h1>")
    with make_client(tmp_path, FakeTranscriber([]), frontend_dist=dist) as client:
        assert client.get("/").text == "<h1>app</h1>"
        assert client.get("/api/health").status_code == 200


def post_reel(client: TestClient, media: Path, image: Path, image_name: str = "face.png") -> Any:
    return client.post(
        "/api/reels",
        files={
            "video": ("clip.MOV", media.read_bytes()),
            "image": (image_name, image.read_bytes()),
        },
    )


@pytest.fixture
def reel_client(tmp_path: Path) -> Iterator[TestClient]:
    transcriber = FakeTranscriber([Segment(start=0, end=0.8, text="Hello")], detected="en")
    with make_client(tmp_path, transcriber, ffmpeg_render=RENDER_FFMPEG) as test_client:
        yield test_client


@requires_libass
def test_create_reel_and_download_video(
    reel_client: TestClient, make_media: MakeMedia, image: Path
) -> None:
    response = post_reel(reel_client, make_media("v.mp4"), image)
    assert response.status_code == 202
    created = response.json()
    assert created["kind"] == "reel"
    assert created["language"] == "auto"

    job = wait_for_status(reel_client, created["id"], {"done", "failed"})
    assert job["status"] == "done"
    assert job["text"] == "Hello"

    video = reel_client.get(f"/api/jobs/{job['id']}/video")
    assert video.status_code == 200
    assert video.headers["content-type"] == "video/mp4"
    assert f'filename="reel-{job["id"]}.mp4"' in video.headers["content-disposition"]
    assert len(video.content) > 1000


def test_create_reel_rejects_unsupported_image(
    reel_client: TestClient, make_media: MakeMedia, image: Path, tmp_path: Path
) -> None:
    response = post_reel(reel_client, make_media("v.mp4"), image, image_name="face.gif")
    assert response.status_code == 415
    assert "jpg" in response.json()["detail"]
    assert list((tmp_path / "work").iterdir()) == []


def test_create_reel_rejects_unsupported_video(
    reel_client: TestClient, image: Path, tmp_path: Path
) -> None:
    response = reel_client.post(
        "/api/reels",
        files={"video": ("clip.txt", b"x"), "image": ("face.png", image.read_bytes())},
    )
    assert response.status_code == 415
    assert list((tmp_path / "work").iterdir()) == []


def test_video_download_is_404_for_transcript_jobs(
    client: TestClient, make_media: MakeMedia
) -> None:
    job_id = post_media(client, make_media("v.mp4"), "v.mp4").json()["id"]
    wait_for_status(client, job_id, {"done"})
    assert client.get(f"/api/jobs/{job_id}/video").status_code == 404


def test_video_download_is_404_for_unknown_job(client: TestClient) -> None:
    assert client.get("/api/jobs/missing/video").status_code == 404


def post_clip(
    client: TestClient, media: Path, start: str, end: str, language: str | None = None
) -> Any:
    return client.post(
        "/api/clips",
        files={"video": ("long.MOV", media.read_bytes())},
        data={"start": start, "end": end, **({"language": language} if language else {})},
    )


@requires_libass
def test_create_clip_and_download_video(reel_client: TestClient, make_media: MakeMedia) -> None:
    response = post_clip(reel_client, make_media("long.mp4", seconds=4), "1", "2.5")
    assert response.status_code == 202
    created = response.json()
    assert created["kind"] == "clip"
    assert (created["clip_start"], created["clip_end"]) == (1, 2.5)

    job = wait_for_status(reel_client, created["id"], {"done", "failed"})
    assert job["status"] == "done"
    video = reel_client.get(f"/api/jobs/{job['id']}/video")
    assert video.status_code == 200
    assert f'filename="clip-{job["id"]}.mp4"' in video.headers["content-disposition"]


@pytest.mark.parametrize(
    ("start", "end", "detail"),
    [
        ("5", "3", "Конец должен быть позже начала"),
        ("-1", "3", "Начало не может быть меньше нуля"),
    ],
)
def test_create_clip_rejects_bad_range(
    reel_client: TestClient,
    make_media: MakeMedia,
    tmp_path: Path,
    start: str,
    end: str,
    detail: str,
) -> None:
    response = post_clip(reel_client, make_media("v.mp4"), start, end)
    assert response.status_code == 422
    assert response.json()["detail"] == detail
    assert list((tmp_path / "work").iterdir()) == []


def test_create_clip_allows_long_pieces(reel_client: TestClient, make_media: MakeMedia) -> None:
    response = post_clip(reel_client, make_media("v.mp4"), "0", "3600")
    assert response.status_code == 202


def test_create_clip_defaults_to_auto_language(
    reel_client: TestClient, make_media: MakeMedia
) -> None:
    assert post_clip(reel_client, make_media("v.mp4"), "0", "1").json()["language"] == "auto"


def test_create_clip_and_reel_use_requested_language(
    tmp_path: Path, make_media: MakeMedia, image: Path
) -> None:
    transcriber = FakeTranscriber([Segment(start=0, end=0.8, text="Բարեւ")], detected="hy")
    with make_client(tmp_path, transcriber, ffmpeg_render=RENDER_FFMPEG) as client:
        clip = post_clip(client, make_media("v.mp4"), "0", "1", language="hy").json()
        reel = client.post(
            "/api/reels",
            files={
                "video": ("clip.MOV", make_media("v.mp4").read_bytes()),
                "image": ("face.png", image.read_bytes()),
            },
            data={"language": "ru"},
        ).json()
        wait_for_status(client, clip["id"], {"done", "failed"})
        wait_for_status(client, reel["id"], {"done", "failed"})
    assert (clip["language"], reel["language"]) == ("hy", "ru")
    assert transcriber.calls == ["hy", "ru"]


@requires_libass
def test_create_clip_and_reel_accept_subtitle_language(
    tmp_path: Path, make_media: MakeMedia, image: Path
) -> None:
    transcriber = FakeTranscriber([Segment(start=0, end=0.8, text="Hello")], detected="en")
    with make_client(tmp_path, transcriber, ffmpeg_render=RENDER_FFMPEG) as client:
        clip = client.post(
            "/api/clips",
            files={"video": ("long.MOV", make_media("v.mp4").read_bytes())},
            data={"start": "0", "end": "1", "translate_to": "ru"},
        ).json()
        reel = client.post(
            "/api/reels",
            files={
                "video": ("clip.MOV", make_media("v.mp4").read_bytes()),
                "image": ("face.png", image.read_bytes()),
            },
            data={"translate_to": "hy"},
        ).json()
        done_clip = wait_for_status(client, clip["id"], {"done", "failed"})
        done_reel = wait_for_status(client, reel["id"], {"done", "failed"})
    assert (clip["translate_to"], reel["translate_to"]) == ("ru", "hy")
    assert done_clip["segments"][0]["translation"] == "[en>ru] Hello"
    assert done_reel["segments"][0]["translation"] == "[en>hy] Hello"


def post_voiceover(client: TestClient, image: Path, text: str, **extra: str) -> Any:
    return client.post(
        "/api/voiceovers",
        files={"image": ("quote.jpg", image.read_bytes())},
        data={"text": text, **extra},
    )


def test_create_voiceover_and_download_video(tmp_path: Path, image: Path) -> None:
    speaker = FakeSpeaker()
    with make_client(tmp_path, FakeTranscriber([]), speaker=speaker) as client:
        response = post_voiceover(client, image, "  Stay positive.  ", voice="chatterbox-male")
        assert response.status_code == 202
        created = response.json()
        assert (created["kind"], created["voice"], created["text"]) == (
            "voiceover",
            "chatterbox-male",
            "Stay positive.",
        )
        job = wait_for_status(client, created["id"], {"done", "failed"})
        video = client.get(f"/api/jobs/{job['id']}/video")
    assert job["status"] == "done"
    assert speaker.calls == [("Stay positive.", "chatterbox-male")]
    assert video.status_code == 200
    assert f'filename="voiceover-{job["id"]}.mp4"' in video.headers["content-disposition"]


def test_create_voiceover_defaults_to_female_voice(tmp_path: Path, image: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([])) as client:
        assert post_voiceover(client, image, "Hi").json()["voice"] == "kokoro-female"


def test_create_voiceover_rejects_empty_text(tmp_path: Path, image: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([])) as client:
        response = post_voiceover(client, image, "   ")
    assert response.status_code == 422
    assert response.json()["detail"] == "Добавь текст для озвучки"
    assert list((tmp_path / "work").iterdir()) == []


def test_create_voiceover_takes_sound_and_background_from_videos(
    tmp_path: Path, make_media: MakeMedia
) -> None:
    speaker = FakeSpeaker()
    with make_client(tmp_path, FakeTranscriber([]), speaker=speaker) as client:
        created = client.post(
            "/api/voiceovers",
            files={
                "image": ("background.mp4", make_media("background.mp4").read_bytes()),
                "sound": ("talk.mp4", make_media("talk.mp4", seconds=2).read_bytes()),
            },
        ).json()
        job = wait_for_status(client, created["id"], {"done", "failed"})
    assert (created["kind"], created["text"], created["captions"]) == ("voiceover", "", False)
    assert job["status"] == "done"
    assert speaker.calls == []


def test_create_voiceover_needs_text_or_sound(tmp_path: Path, image: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([])) as client:
        response = client.post(
            "/api/voiceovers", files={"image": ("quote.jpg", image.read_bytes())}
        )
    assert response.status_code == 422
    assert response.json()["detail"] == "Добавь текст для озвучки"
    assert list((tmp_path / "work").iterdir()) == []


def test_create_voiceover_keeps_the_background_piece(tmp_path: Path, image: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([])) as client:
        job = post_voiceover(client, image, "Hi", background_start="1.5", background_end="4").json()
    assert (job["clip_start"], job["clip_end"]) == (1.5, 4)


def test_create_voiceover_rejects_a_backwards_background_piece(tmp_path: Path, image: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([])) as client:
        response = post_voiceover(client, image, "Hi", background_start="4", background_end="2")
    assert response.status_code == 422
    assert response.json()["detail"] == "Конец должен быть позже начала"
    assert list((tmp_path / "work").iterdir()) == []


def test_create_voiceover_remembers_captions(tmp_path: Path, image: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([])) as client:
        assert post_voiceover(client, image, "Hi", captions="true").json()["captions"] is True


def test_create_voiceover_rejects_unsupported_image(tmp_path: Path, image: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([])) as client:
        response = client.post(
            "/api/voiceovers",
            files={"image": ("quote.gif", image.read_bytes())},
            data={"text": "Hi"},
        )
    assert response.status_code == 415


def test_voice_sample_is_generated_once_and_cached(tmp_path: Path) -> None:
    speaker = FakeSpeaker()
    with make_client(
        tmp_path, FakeTranscriber([]), speaker=speaker, voice_cache_dir=tmp_path / "voices"
    ) as client:
        first = client.get("/api/voices/chatterbox-female/sample")
        second = client.get("/api/voices/chatterbox-female/sample")
    assert first.status_code == second.status_code == 200
    assert first.headers["content-type"] == "audio/wav"
    assert first.content == second.content
    assert speaker.calls == [(SAMPLE_TEXT, "chatterbox-female")]


def test_voice_sample_rejects_unknown_voice(client: TestClient) -> None:
    assert client.get("/api/voices/robot/sample").status_code == 422


def test_orpheus_voices_are_gone(client: TestClient) -> None:
    assert client.get("/api/voices/orpheus-female/sample").status_code == 422


def test_voice_sample_reports_speech_failure(tmp_path: Path) -> None:
    speaker = FakeSpeaker(SpeechError("Не найдена программа озвучки: x"))
    with make_client(
        tmp_path, FakeTranscriber([]), speaker=speaker, voice_cache_dir=tmp_path / "voices"
    ) as client:
        response = client.get("/api/voices/chatterbox-male/sample")
    assert response.status_code == 503
    assert response.json()["detail"] == "Не найдена программа озвучки: x"
    assert list((tmp_path / "voices").iterdir()) == []


def music_bytes(tmp_path: Path) -> bytes:
    path = tmp_path / "music.mp3"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-t",
            "0.7",
            "-i",
            "sine=frequency=330",
            str(path),
        ],
        check=True,
    )
    return path.read_bytes()


def test_create_voiceover_with_music(tmp_path: Path, image: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([])) as client:
        created = client.post(
            "/api/voiceovers",
            files={
                "image": ("quote.jpg", image.read_bytes()),
                "music": ("calm.MP3", music_bytes(tmp_path)),
            },
            data={"text": "Hi", "music_volume": "0.3"},
        ).json()
        job = wait_for_status(client, created["id"], {"done", "failed"})
    assert created["music_volume"] == 0.3
    assert job["status"] == "done"
    assert [p.name for p in (tmp_path / "work").glob("*.*")] == [f"{job['id']}.mp4"]


@requires_libass
def test_create_clip_with_music(
    reel_client: TestClient, make_media: MakeMedia, tmp_path: Path
) -> None:
    created = reel_client.post(
        "/api/clips",
        files={
            "video": ("long.MOV", make_media("long.mp4", seconds=3).read_bytes()),
            "music": ("calm.m4a", music_bytes(tmp_path)),
        },
        data={"start": "0.5", "end": "2"},
    ).json()
    job = wait_for_status(reel_client, created["id"], {"done", "failed"})
    assert created["music_volume"] == 0.15
    assert job["status"] == "done"


def two_tone_music(path: Path) -> bytes:
    silence = "anullsrc=r=44100:cl=mono:d=4"
    tone = "sine=frequency=440:duration=4"
    subprocess.run(
        [
            *("ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", silence),
            *("-f", "lavfi", "-i", tone),
            *("-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1", str(path)),
        ],
        check=True,
    )
    return path.read_bytes()


def submitted_music(
    folder: Path, image: Path, name: str, **data: str
) -> tuple[Any, list[Path | None]]:
    folder.mkdir(exist_ok=True)
    received: list[Path | None] = []

    class Queue:
        def submit(
            self,
            job_id: str,
            media: Path | None = None,
            image: Path | None = None,
            music: Path | None = None,
        ) -> None:
            received.append(music)

        def output_path(self, job: Job) -> Path:
            return folder / job.id

    settings = Settings(_env_file=None, work_dir=folder / "work")  # type: ignore[call-arg]
    app = create_app(settings, speaker=FakeSpeaker(), queue=Queue())
    with TestClient(app) as client:
        response = client.post(
            "/api/voiceovers",
            files={
                "image": ("q.png", image.read_bytes()),
                "music": (name, two_tone_music(folder / name)),
            },
            data={"text": "Hi", **data},
        )
    return response, received


def loudness(path: Path) -> float:
    samples = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-"],
        check=True,
        capture_output=True,
    ).stdout
    return float(np.abs(np.frombuffer(samples, dtype=np.float32)).mean())


def test_uses_only_the_chosen_piece_of_the_music(tmp_path: Path, image: Path) -> None:
    quiet, [silence] = submitted_music(
        tmp_path / "quiet", image, "track.m4a", music_start="1", music_end="3"
    )
    loud, [tone] = submitted_music(
        tmp_path / "loud", image, "track.m4a", music_start="5", music_end="7"
    )
    assert (quiet.status_code, loud.status_code) == (202, 202)
    assert silence and tone
    assert loudness(silence) < 0.001 < 0.05 < loudness(tone)
    assert probe_duration(tone) == pytest.approx(2, abs=0.1)


def test_music_without_an_end_plays_to_the_end_of_the_track(tmp_path: Path, image: Path) -> None:
    _, [music] = submitted_music(tmp_path, image, "track.m4a", music_start="6")
    assert music
    assert probe_duration(music) == pytest.approx(2, abs=0.1)


@pytest.mark.parametrize(
    "piece",
    [
        {"music_start": "5", "music_end": "3"},
        {"music_start": "-1"},
        {"music_start": "60"},
        {"music_start": "nan"},
    ],
)
def test_rejects_a_wrong_piece_of_the_music(
    tmp_path: Path, image: Path, piece: dict[str, str]
) -> None:
    response, received = submitted_music(tmp_path, image, "track.m4a", **piece)
    assert response.status_code == 422
    assert received == []
    assert list((tmp_path / "work").iterdir()) == []


def test_create_voiceover_without_music_has_no_volume(tmp_path: Path, image: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([])) as client:
        assert post_voiceover(client, image, "Hi").json()["music_volume"] is None


def test_create_voiceover_rejects_unsupported_music(tmp_path: Path, image: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([])) as client:
        response = client.post(
            "/api/voiceovers",
            files={
                "image": ("quote.jpg", image.read_bytes()),
                "music": ("calm.txt", b"x"),
            },
            data={"text": "Hi"},
        )
    assert response.status_code == 415
    assert list((tmp_path / "work").iterdir()) == []


def test_create_voiceover_rejects_music_volume_out_of_range(tmp_path: Path, image: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([])) as client:
        response = post_voiceover(client, image, "Hi", music_volume="1.5")
    assert response.status_code == 422


def test_frontend_pages_fall_back_to_index(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<h1>app</h1>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    with make_client(tmp_path, FakeTranscriber([]), frontend_dist=dist) as client:
        assert client.get("/clip").text == "<h1>app</h1>"
        assert client.get("/voiceover").status_code == 200
        assert client.get("/assets/app.js").text == "console.log(1)"
        assert client.get("/assets/missing.js").status_code == 404
        assert client.get("/api/missing").status_code == 404


YOUTUBE_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"


def download_client(
    tmp_path: Path, downloader: FakeDownloader, transcriber: FakeTranscriber | None = None
) -> TestClient:
    return make_client(
        tmp_path,
        transcriber or FakeTranscriber([Segment(start=0, end=0.8, text="Hello")], detected="en"),
        downloader=downloader,
        ffmpeg_render=RENDER_FFMPEG,
    )


def finish_download(client: TestClient, mode: str = "video") -> dict[str, Any]:
    response = client.post("/api/downloads", data={"url": YOUTUBE_URL, "mode": mode})
    assert response.status_code == 202
    return wait_for_status(client, response.json()["id"], {"done", "failed"})


def test_download_video_and_save_it_with_its_title(tmp_path: Path, make_media: MakeMedia) -> None:
    downloader = FakeDownloader(make_media("v.mp4"))
    with download_client(tmp_path, downloader) as client:
        job = finish_download(client)
        video = client.get(f"/api/jobs/{job['id']}/video")
    assert job["status"] == "done"
    assert job["kind"] == "download"
    assert job["title"] == "Me at the zoo: part 1/2"
    assert downloader.calls == [(YOUTUBE_URL, "video")]
    assert video.status_code == 200
    assert video.headers["content-type"] == "video/mp4"
    assert video.headers["content-disposition"].endswith("''Me%20at%20the%20zoo%20part%201%202.mp4")


def test_download_audio_is_served_as_m4a(tmp_path: Path) -> None:
    with download_client(tmp_path, FakeDownloader()) as client:
        job = finish_download(client, "audio")
        audio = client.get(f"/api/jobs/{job['id']}/video")
    assert job["download_mode"] == "audio"
    assert audio.headers["content-type"] == "audio/mp4"
    assert audio.headers["content-disposition"].endswith("''Me%20at%20the%20zoo%20part%201%202.m4a")


@pytest.mark.parametrize(
    "url", ["https://vimeo.com/123", "not a link", "https://youtube.com.evil.com/x"]
)
def test_download_rejects_links_outside_youtube_and_instagram(tmp_path: Path, url: str) -> None:
    downloader = FakeDownloader()
    with download_client(tmp_path, downloader) as client:
        response = client.post("/api/downloads", data={"url": url})
    assert response.status_code == 422
    assert response.json()["detail"] == "Нужна ссылка на YouTube или Instagram"
    assert downloader.calls == []


@requires_libass
def test_clip_from_downloaded_video_keeps_the_download(
    tmp_path: Path, make_media: MakeMedia
) -> None:
    with download_client(tmp_path, FakeDownloader(make_media("long.mp4", seconds=4))) as client:
        source = finish_download(client)
        response = client.post(
            "/api/clips", data={"source_job": source["id"], "start": "1", "end": "2.5"}
        )
        assert response.status_code == 202
        clip = wait_for_status(client, response.json()["id"], {"done", "failed"})
        again = client.get(f"/api/jobs/{source['id']}/video")
    assert clip["status"] == "done"
    assert clip["text"] == "Hello"
    assert again.status_code == 200


def test_clip_rejects_unknown_source_job(tmp_path: Path) -> None:
    with download_client(tmp_path, FakeDownloader()) as client:
        response = client.post(
            "/api/clips", data={"source_job": "missing", "start": "0", "end": "1"}
        )
    assert response.status_code == 404


def test_clip_rejects_audio_download_as_source(tmp_path: Path) -> None:
    with download_client(tmp_path, FakeDownloader()) as client:
        source = finish_download(client, "audio")
        response = client.post(
            "/api/clips", data={"source_job": source["id"], "start": "0", "end": "1"}
        )
    assert response.status_code == 422
    assert response.json()["detail"] == "Для отрывка нужно скачанное видео"


def test_clip_needs_video_or_source_job(tmp_path: Path) -> None:
    with download_client(tmp_path, FakeDownloader()) as client:
        response = client.post("/api/clips", data={"start": "0", "end": "1"})
    assert response.status_code == 422
    assert response.json()["detail"] == "Загрузи видео"


def scan(client: TestClient, media: Path) -> dict[str, Any]:
    response = client.post("/api/cleanups/scan", files={"video": ("story.MOV", media.read_bytes())})
    assert response.status_code == 202
    assert response.json()["kind"] == "scan"
    return wait_for_status(client, response.json()["id"], {"done", "failed"})


def test_scan_then_wipe_chosen_regions(client: TestClient, make_media: MakeMedia) -> None:
    found = scan(client, make_media("v.mp4", seconds=2))
    assert found["status"] == "done"
    [text] = found["regions"]
    assert text["text"] == "Follow"

    response = client.post(
        "/api/cleanups",
        data={"source_job": found["id"], "regions": json.dumps([text]), "mode": "fast"},
    )
    assert response.status_code == 202
    assert response.json()["clean_mode"] == "fast"
    cleaned = wait_for_status(client, response.json()["id"], {"done", "failed"})
    assert cleaned["status"] == "done"
    assert cleaned["kind"] == "cleanup"
    video = client.get(f"/api/jobs/{cleaned['id']}/video")
    assert video.status_code == 200
    assert video.headers["content-type"] == "video/mp4"

    again = client.post(
        "/api/cleanups", data={"source_job": found["id"], "regions": json.dumps([text])}
    )
    assert again.status_code == 202


def test_cleanup_needs_at_least_one_region(client: TestClient, make_media: MakeMedia) -> None:
    found = scan(client, make_media("v.mp4"))
    response = client.post("/api/cleanups", data={"source_job": found["id"], "regions": "[]"})
    assert response.status_code == 422
    assert response.json()["detail"] == "Отметь, что убрать"


def test_cleanup_rejects_broken_regions(client: TestClient, make_media: MakeMedia) -> None:
    found = scan(client, make_media("v.mp4"))
    response = client.post(
        "/api/cleanups", data={"source_job": found["id"], "regions": '[{"x": 1}]'}
    )
    assert response.status_code == 422


def test_scan_remembers_the_chosen_mode(client: TestClient, make_media: MakeMedia) -> None:
    response = client.post(
        "/api/cleanups/scan",
        files={"video": ("story.MOV", make_media("v.mp4").read_bytes())},
        data={"mode": "best"},
    )
    assert response.status_code == 202
    assert response.json()["clean_mode"] == "best"


def test_scan_reads_text_with_the_configured_reader_by_default(
    tmp_path: Path, make_media: MakeMedia
) -> None:
    with make_client(tmp_path, FakeTranscriber([]), text_readers=["rapid"]) as client:
        response = client.post(
            "/api/cleanups/scan", files={"video": ("v.mp4", make_media("v.mp4").read_bytes())}
        )
    assert response.json()["text_reader"] == "rapid"


def test_scan_reads_text_with_the_chosen_reader(client: TestClient, make_media: MakeMedia) -> None:
    response = client.post(
        "/api/cleanups/scan",
        files={"video": ("v.mp4", make_media("v.mp4").read_bytes())},
        data={"reader": "rapid"},
    )
    assert response.json()["text_reader"] == "rapid"
    found = wait_for_status(client, response.json()["id"], {"done", "failed"})
    assert [r["text"] for r in found["regions"]] == ["Rapid"]


def test_lists_the_enabled_text_readers(tmp_path: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([]), text_readers=["rapid"]) as client:
        assert client.get("/api/text-readers").json() == ["rapid"]


def test_scan_refuses_a_disabled_text_reader(tmp_path: Path, make_media: MakeMedia) -> None:
    with make_client(tmp_path, FakeTranscriber([]), text_readers=["rapid"]) as client:
        response = client.post(
            "/api/cleanups/scan",
            files={"video": ("v.mp4", make_media("v.mp4").read_bytes())},
            data={"reader": "vision"},
        )
    assert response.status_code == 422
    assert response.json()["detail"] == "Этот способ поиска текста выключен на сервере"


def test_cleanup_needs_a_scanned_video(client: TestClient, make_media: MakeMedia) -> None:
    job_id = post_media(client, make_media("v.mp4"), "v.mp4").json()["id"]
    wait_for_status(client, job_id, {"done"})
    response = client.post("/api/cleanups", data={"source_job": job_id, "regions": "[]"})
    assert response.status_code == 422
    assert response.json()["detail"] == "Сначала найди текст и лого в видео"


def post_edit(client: TestClient, source: str, **extra: str) -> Any:
    return client.post("/api/edits", data={"source_job": source, "start": "0", "end": "2", **extra})


@requires_libass
def test_edit_downloaded_video_with_new_voice(tmp_path: Path, make_media: MakeMedia) -> None:
    speaker = FakeSpeaker()
    with make_client(
        tmp_path,
        FakeTranscriber([Segment(start=0.2, end=1, text="Hello")], detected="en"),
        downloader=FakeDownloader(make_media("long.mp4", seconds=3)),
        speaker=speaker,
        ffmpeg_render=RENDER_FFMPEG,
    ) as client:
        source = finish_download(client)
        response = post_edit(client, source["id"], clean="true", voice="kokoro-male")
        assert response.status_code == 202
        created = response.json()
        assert created["clean_mode"] == "quality"
        assert (created["kind"], created["clean"], created["voice"]) == (
            "edit",
            True,
            "kokoro-male",
        )
        job = wait_for_status(client, created["id"], {"done", "failed"})
        video = client.get(f"/api/jobs/{job['id']}/video")
    assert job["status"] == "done", job["error"]
    assert speaker.calls == [("Hello", "kokoro-male")]
    assert video.status_code == 200


def test_edit_refuses_voice_with_non_english_subtitles(tmp_path: Path) -> None:
    with download_client(tmp_path, FakeDownloader()) as client:
        response = post_edit(client, "missing", translate_to="ru", voice="kokoro-male")
    assert response.status_code == 422
    assert response.json()["detail"] == ENGLISH_ONLY_MESSAGE


def test_edit_reads_text_with_the_chosen_reader(tmp_path: Path, make_media: MakeMedia) -> None:
    with download_client(tmp_path, FakeDownloader(make_media("long.mp4", seconds=3))) as client:
        source = finish_download(client)
        response = post_edit(client, source["id"], clean="true", reader="rapid")
    assert response.status_code == 202
    assert response.json()["text_reader"] == "rapid"


def test_edit_refuses_a_disabled_text_reader(tmp_path: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([]), text_readers=["rapid"]) as client:
        response = post_edit(client, "missing", clean="true", reader="vision")
    assert response.status_code == 422
    assert response.json()["detail"] == "Этот способ поиска текста выключен на сервере"


@requires_libass
def test_edit_with_own_text(tmp_path: Path, make_media: MakeMedia) -> None:
    speaker = FakeSpeaker()
    with make_client(
        tmp_path,
        FakeTranscriber([]),
        downloader=FakeDownloader(make_media("long.mp4", seconds=3)),
        speaker=speaker,
        ffmpeg_render=RENDER_FFMPEG,
    ) as client:
        source = finish_download(client)
        response = post_edit(client, source["id"], text="  Stay positive. ", translate_to="ru")
        job = wait_for_status(client, response.json()["id"], {"done", "failed"})
    assert response.status_code == 202
    assert response.json()["text"] == "Stay positive."
    assert response.json()["translate_to"] is None
    assert job["status"] == "done", job["error"]
    assert speaker.calls == [("Stay positive.", "kokoro-female")]


@pytest.mark.parametrize("text", ["Привет, это я", "Բարեւ", "..."])
def test_edit_rejects_text_the_voice_cannot_read(
    tmp_path: Path, make_media: MakeMedia, text: str
) -> None:
    downloader = FakeDownloader(make_media("long.mp4", seconds=3))
    with download_client(tmp_path, downloader) as client:
        response = post_edit(client, finish_download(client)["id"], text=text)
    assert response.status_code == 422
    assert response.json()["detail"] == "Голоса читают только английский текст"


def test_edit_needs_a_downloaded_video(tmp_path: Path) -> None:
    with download_client(tmp_path, FakeDownloader()) as client:
        assert post_edit(client, "missing").status_code == 404


def test_login_accepts_the_configured_pair(tmp_path: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([]), login="admin", password="s3cret") as client:
        response = client.post("/api/login", data={"login": "admin", "password": "s3cret"})
    assert response.status_code == 204


@pytest.mark.parametrize(("login", "password"), [("admin", "wrong"), ("other", "s3cret"), ("", "")])
def test_login_rejects_a_wrong_pair(tmp_path: Path, login: str, password: str) -> None:
    with make_client(tmp_path, FakeTranscriber([]), login="admin", password="s3cret") as client:
        response = client.post("/api/login", data={"login": login, "password": password})
    assert response.status_code == 401
    assert response.json()["detail"] == "Неверный логин или пароль"


def test_login_is_closed_until_configured(tmp_path: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([])) as client:
        response = client.post("/api/login", data={"login": "", "password": ""})
    assert response.status_code == 503
    assert response.json()["detail"] == "Вход не настроен на сервере"


class FakeQueue:
    def __init__(self, work_dir: Path) -> None:
        self.work_dir = work_dir
        self.submitted: list[tuple[str, Path | None]] = []

    def submit(
        self,
        job_id: str,
        media: Path | None = None,
        image: Path | None = None,
        music: Path | None = None,
    ) -> None:
        self.submitted.append((job_id, media))

    def output_path(self, job: Job) -> Path:
        return self.work_dir / f"{job.id}.mp4"


def test_app_with_queue_hands_jobs_to_it(tmp_path: Path, make_media: MakeMedia) -> None:
    settings = Settings(_env_file=None, work_dir=tmp_path / "work")  # type: ignore[call-arg]
    queue = FakeQueue(settings.work_dir)
    with TestClient(create_app(settings, store=JobStore(), queue=queue)) as client:
        response = post_media(client, make_media("talk.mp4"), "talk.mp4")
        job = client.get(f"/api/jobs/{response.json()['id']}").json()
    assert response.status_code == 202
    [(job_id, media)] = queue.submitted
    assert job_id == job["id"]
    assert media is not None and media.parent == settings.work_dir
    assert job["status"] == "queued"


def test_start_keeps_work_dir_when_clearing_is_off(tmp_path: Path) -> None:
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    (work_dir / "old.mp4").write_bytes(b"x")
    with make_client(tmp_path, FakeTranscriber([]), clear_work_dir=False):
        assert (work_dir / "old.mp4").is_file()


def logged_in_client(tmp_path: Path) -> TestClient:
    return make_client(
        tmp_path,
        FakeTranscriber([]),
        downloader=FakeDownloader(),
        login="admin",
        password="s3cret",
        session_key="k3y",
    )


def log_in(client: TestClient) -> Any:
    return client.post("/api/login", data={"login": "admin", "password": "s3cret"})


def test_api_is_closed_without_cookie_when_login_set(tmp_path: Path) -> None:
    with logged_in_client(tmp_path) as client:
        response = client.get("/api/text-readers")
        assert client.get("/api/health").status_code == 200
    assert response.status_code == 401
    assert response.json() == {"detail": "Нужно войти"}


def test_login_cookie_opens_api_and_video_links(tmp_path: Path) -> None:
    with logged_in_client(tmp_path) as client:
        response = log_in(client)
        created = client.post("/api/downloads", data={"url": YOUTUBE_URL})
        job = wait_for_status(client, created.json()["id"], {"done", "failed"})
        video = client.get(f"/api/jobs/{job['id']}/video")
    assert response.status_code == 204
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("vt_session=")
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert created.status_code == 202
    assert video.status_code == 200


def test_forged_cookie_is_rejected(tmp_path: Path) -> None:
    with logged_in_client(tmp_path) as client:
        client.cookies.set("vt_session", "forged")
        assert client.get("/api/text-readers").status_code == 401


def test_logout_clears_cookie(tmp_path: Path) -> None:
    with logged_in_client(tmp_path) as client:
        log_in(client)
        assert client.get("/api/text-readers").status_code == 200
        assert client.post("/api/logout").status_code == 204
        assert client.get("/api/text-readers").status_code == 401


def test_api_stays_open_without_login(client: TestClient) -> None:
    assert client.get("/api/text-readers").status_code == 200
