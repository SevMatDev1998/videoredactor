import io
import json
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.editor import EditorProject
from app.remote import FileTable
from app.schemas import Segment
from app.uploads import remove_older_than
from app.youtube import UNREADABLE_VIDEO_MESSAGE, DownloadError
from tests.conftest import (
    RENDER_FFMPEG,
    FakeDownloader,
    FakeFaceDetector,
    FakePublisher,
    FakeSpeaker,
    FakeTextDetector,
    FakeTranscriber,
    GrayInpainter,
    MakeMedia,
    QuarterSeparator,
    requires_libass,
)
from tests.test_api import (
    YOUTUBE_URL,
    finish_download,
    make_client,
    post_edit,
    wait_for_status,
)
from tests.test_framing import frame_size
from tests.test_separation import read_sound

HELLO = [Segment(start=0.2, end=1, text="Hello")]


class Studio:
    def __init__(self, tmp_path: Path, video: Path) -> None:
        self.work_dir = tmp_path / "work"
        self.transcriber = FakeTranscriber(HELLO, detected="en")
        self.speaker = FakeSpeaker()
        self.detector = FakeTextDetector()
        self.inpainter = GrayInpainter()
        self.separator = QuarterSeparator()
        self.faces = FakeFaceDetector()
        self.downloader = FakeDownloader(video)
        self._tmp_path = tmp_path
        self._video = video

    def open(self, **options: Any) -> TestClient:
        return make_client(
            self._tmp_path,
            self.transcriber,
            speaker=self.speaker,
            downloader=self.downloader,
            text_detector=self.detector,
            inpainter=self.inpainter,
            separator=self.separator,
            face_detector=self.faces,
            ffmpeg_render=RENDER_FFMPEG,
            **options,
        )


@pytest.fixture
def studio(tmp_path: Path, make_media: MakeMedia) -> Studio:
    return Studio(tmp_path, make_media("long.mp4", seconds=3))


def finish_edit(client: TestClient, source: str, **extra: str) -> dict[str, Any]:
    response = post_edit(client, source, **extra)
    assert response.status_code == 202, response.text
    job = wait_for_status(client, response.json()["id"], {"done", "failed"})
    assert job["status"] == "done", job["error"]
    return job


@requires_libass
def test_the_reel_and_its_settings_survive_a_restart(studio: Studio, make_media: MakeMedia) -> None:
    track = make_media("track.m4a", seconds=3).read_bytes()
    with studio.open() as client:
        source = finish_download(client)
        other = finish_download(client)
        response = client.post(
            "/api/edits",
            data={
                "source_job": source["id"],
                "start": "0.5",
                "end": "2",
                "text": "Stay positive.",
                "voice": "kokoro-male",
                "music_volume": "0.3",
                "music_start": "1",
                "music_end": "2",
            },
            files={"music": ("calm.m4a", track)},
        )
        job = wait_for_status(client, response.json()["id"], {"done", "failed"})
        assert job["status"] == "done", job["error"]

    with studio.open() as client:
        restored = client.get("/api/editor").json()
        assert restored == job
        assert restored["source_job"] == source["id"]
        assert (restored["clip_start"], restored["clip_end"]) == (0.5, 2)
        assert (restored["script"], restored["voice"]) == ("Stay positive.", "kokoro-male")
        assert (restored["music_name"], restored["music_volume"]) == ("calm.m4a", 0.3)
        assert (restored["music_start"], restored["music_end"]) == (1, 2)
        assert client.get(f"/api/jobs/{job['id']}/video").status_code == 200
        assert client.get(f"/api/jobs/{job['id']}/music").content == track
        assert client.get(f"/api/jobs/{source['id']}").json()["title"] == source["title"]
        assert client.get(f"/api/jobs/{source['id']}/video").status_code == 200
        assert client.get(f"/api/jobs/{other['id']}").status_code == 404
        assert not list(studio.work_dir.rglob(f"{other['id']}*"))


@requires_libass
def test_changing_only_the_music_repeats_nothing_else(
    studio: Studio, make_media: MakeMedia
) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        options = {"clean": "true", "voice": "kokoro-male"}
        finish_edit(client, source, **options)
        before = (studio.detector.frames, studio.inpainter.calls)
        response = client.post(
            "/api/edits",
            data={"source_job": source, "start": "0", "end": "2", **options},
            files={"music": ("calm.m4a", make_media("track.m4a", seconds=3).read_bytes())},
        )
        job = wait_for_status(client, response.json()["id"], {"done", "failed"})
    assert job["status"] == "done", job["error"]
    assert len(studio.transcriber.calls) == 1
    assert studio.speaker.calls == [("Hello", "kokoro-male")]
    assert (studio.detector.frames, studio.inpainter.calls) == before


@requires_libass
def test_changing_the_voice_repeats_only_the_voice(studio: Studio) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        finish_edit(client, source, voice="kokoro-male")
        finish_edit(client, source, voice="kokoro-female")
    assert len(studio.transcriber.calls) == 1
    assert studio.speaker.calls == [("Hello", "kokoro-male"), ("Hello", "kokoro-female")]


@requires_libass
def test_own_text_is_read_once_until_it_changes(studio: Studio) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        finish_edit(client, source, text="Stay positive.")
        finish_edit(client, source, text="Stay positive.", music_volume="0.5")
        finish_edit(client, source, text="Keep going.")
    assert [text for text, _ in studio.speaker.calls] == ["Stay positive.", "Keep going."]


@requires_libass
def test_removes_the_music_once_and_hears_the_speech_without_it(studio: Studio) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        plain = finish_edit(client, source)
        assert studio.separator.blocks == []
        assert plain["remove_music"] is False

        job = finish_edit(client, source, remove_music="true")
        assert job["remove_music"] is True
        assert len(studio.separator.blocks) == 1
        assert len(studio.transcriber.calls) == 2

        finish_edit(client, source, remove_music="true", clean="true")
        assert len(studio.separator.blocks) == 1
        assert len(studio.transcriber.calls) == 2


@requires_libass
def test_the_reel_gets_the_sound_without_music(studio: Studio, tmp_path: Path) -> None:
    studio.separator.share = 0.0
    with studio.open() as client:
        source = finish_download(client)["id"]
        job = finish_edit(client, source, remove_music="true")
        reel = tmp_path / "reel.mp4"
        reel.write_bytes(client.get(f"/api/jobs/{job['id']}/video").content)
    assert read_sound(reel).std() < 0.001


@requires_libass
def test_another_voice_leaves_no_music_to_remove(studio: Studio) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        dubbed = finish_edit(client, source, remove_music="true", voice="kokoro-male")
        own = finish_edit(client, source, remove_music="true", text="Stay positive.")
    assert (dubbed["remove_music"], own["remove_music"]) == (False, False)
    assert studio.separator.blocks == []


@requires_libass
def test_changing_only_the_frame_repeats_nothing_else(studio: Studio) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        finish_edit(client, source, clean="true")
        before = (studio.detector.frames, studio.inpainter.calls)
        assert studio.faces.frames == 0

        finish_edit(client, source, clean="true", frame="fill")
        finish_edit(client, source, clean="true", frame="face", zoom="1.5")
        found = studio.faces.frames
        finish_edit(client, source, clean="true", frame="face", zoom="1.2")
        finish_edit(client, source, clean="true", frame="fill", zoom="2")
    assert found > 0
    assert studio.faces.frames == found
    assert len(studio.transcriber.calls) == 1
    assert (studio.detector.frames, studio.inpainter.calls) == before


@requires_libass
@pytest.mark.parametrize(
    "frame",
    [
        {"frame": "fill"},
        {"frame": "face", "zoom": "1.3"},
        {"frame": "manual", "crop": '{"x": 0.2, "y": 0, "w": 0.5, "h": 1}'},
    ],
)
def test_every_frame_makes_a_vertical_reel(
    studio: Studio, tmp_path: Path, frame: dict[str, str]
) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        job = finish_edit(client, source, **frame)
        reel = tmp_path / "reel.mp4"
        reel.write_bytes(client.get(f"/api/jobs/{job['id']}/video").content)
        restored = client.get("/api/editor").json()
    assert frame_size(reel) == (1080, 1920)
    assert restored["frame"] == frame["frame"]
    assert restored["zoom"] == float(frame.get("zoom", 1))


@requires_libass
def test_a_manual_frame_keeps_its_area(studio: Studio) -> None:
    area = {"x": 0.2, "y": 0.1, "w": 0.5, "h": 0.8}
    with studio.open() as client:
        source = finish_download(client)["id"]
        job = finish_edit(client, source, frame="manual", crop=json.dumps(area))
    assert job["crop"] == area


@pytest.mark.parametrize(
    "extra",
    [
        {"frame": "manual"},
        {"frame": "manual", "crop": "not json"},
        {"frame": "manual", "crop": '{"x": 0.8, "y": 0, "w": 0.5, "h": 1}'},
        {"frame": "fill", "zoom": "3"},
        {"frame": "fill", "zoom": "0.5"},
    ],
)
def test_refuses_a_frame_it_cannot_make(studio: Studio, extra: dict[str, str]) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        response = post_edit(client, source, **extra)
    assert response.status_code == 422


@requires_libass
def test_a_cropped_reel_takes_the_sharper_piece_once(studio: Studio, make_media: MakeMedia) -> None:
    studio.downloader.sharp = make_media("sharp.mp4", seconds=3, size="128x128")
    with studio.open() as client:
        source = finish_download(client)
        assert source["best_height"] == 1080
        finish_edit(client, source["id"])
        assert studio.downloader.pieces == []
        finish_edit(client, source["id"], frame="fill")
        finish_edit(client, source["id"], frame="face", zoom="1.5")
        finish_edit(client, source["id"], frame="fill", clean="true")
    assert studio.downloader.pieces == [(YOUTUBE_URL, 0.0, 2.0)]
    assert len(studio.transcriber.calls) == 1


@requires_libass
def test_a_refused_sharp_piece_still_makes_the_reel(studio: Studio, make_media: MakeMedia) -> None:
    studio.downloader.sharp = make_media("sharp.mp4", seconds=3, size="128x128")
    studio.downloader.sharp_error = DownloadError("refused")
    with studio.open() as client:
        source = finish_download(client)["id"]
        finish_edit(client, source, frame="fill")
    assert len(studio.downloader.pieces) == 1


@requires_libass
def test_an_uploaded_video_is_never_downloaded_again(studio: Studio, make_media: MakeMedia) -> None:
    studio.downloader.sharp = make_media("sharp.mp4", seconds=3, size="128x128")
    with studio.open() as client:
        response = client.post(
            "/api/sources",
            files={"video": ("mine.mp4", make_media("mine.mp4", seconds=3).read_bytes())},
        )
        source = wait_for_status(client, response.json()["id"], {"done", "failed"})
        assert source["best_height"] is None
        finish_edit(client, source["id"], frame="fill")
    assert studio.downloader.pieces == []


def finish_speech(client: TestClient, source: str, start: float, end: float) -> dict[str, Any]:
    response = client.post(
        "/api/speech", data={"source_job": source, "start": str(start), "end": str(end)}
    )
    assert response.status_code == 202, response.text
    job = wait_for_status(client, response.json()["id"], {"done", "failed"})
    assert job["status"] == "done", job["error"]
    return job


def test_hears_the_source_piece_by_piece_and_remembers_it(studio: Studio) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        first = finish_speech(client, source, 0, 2)
        again = finish_speech(client, source, 0, 2)
        wider = finish_speech(client, source, 1, 3)
    assert first["kind"] == "speech"
    assert first["heard"] == [[0, 2]]
    assert [word["text"] for word in first["words"]] == ["Hello"]
    assert again["words"] == first["words"]
    assert wider["heard"] == [[0, 3]]
    assert [word["start"] for word in wider["words"]] == [0.2, 2.2]
    assert wider["detected_language"] == "en"
    assert studio.transcriber.calls == ["auto", "en"]


def test_speech_needs_a_downloaded_video(studio: Studio) -> None:
    with studio.open() as client:
        response = client.post("/api/speech", data={"source_job": "nope", "start": "0", "end": "2"})
    assert response.status_code == 404


def test_speech_refuses_a_wrong_range(studio: Studio) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        response = client.post("/api/speech", data={"source_job": source, "start": "3", "end": "1"})
    assert response.status_code == 422


HEADING = {
    "text": "The game of life 🎭",
    "place": "top",
    "size": "medium",
    "color": "yellow",
    "box": True,
    "seconds": 1.0,
}


def heading_layer() -> bytes:
    picture = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    picture.paste((255, 0, 0, 255), (100, 200, 980, 400))
    kept = io.BytesIO()
    picture.save(kept, "PNG")
    return kept.getvalue()


def post_heading(
    client: TestClient, source: str, heading: dict[str, Any] | str, **extra: Any
) -> Any:
    return client.post(
        "/api/edits",
        data={
            "source_job": source,
            "start": "0",
            "end": "2",
            "heading": heading if isinstance(heading, str) else json.dumps(heading),
        },
        files={"heading_layer": ("heading.png", heading_layer(), "image/png")},
        **extra,
    )


def pixel(video: Path, seconds: float, x: int, y: int) -> tuple[int, int, int]:
    raw = subprocess.run(
        [
            *("ffmpeg", "-loglevel", "error", "-ss", str(seconds), "-i", str(video)),
            *("-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"),
        ],
        capture_output=True,
        check=True,
    ).stdout
    red, green, blue = np.frombuffer(raw, np.uint8).reshape(1920, 1080, 3)[y, x]
    return int(red), int(green), int(blue)


@requires_libass
def test_shows_the_heading_only_for_its_first_seconds(studio: Studio, tmp_path: Path) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        response = post_heading(client, source, HEADING)
        assert response.status_code == 202, response.text
        job = wait_for_status(client, response.json()["id"], {"done", "failed"})
        reel = tmp_path / "reel.mp4"
        reel.write_bytes(client.get(f"/api/jobs/{job['id']}/video").content)
        restored = client.get("/api/editor").json()
    assert job["status"] == "done", job["error"]
    stored = {**HEADING, "band": 0, "bar": "dark", "offset": None}
    assert job["heading"] == stored
    assert restored["heading"] == stored
    early, late = pixel(reel, 0.3, 540, 300), pixel(reel, 1.6, 540, 300)
    assert early[0] > 180 and early[1] < 80
    assert not (late[0] > 180 and late[1] < 80)


@requires_libass
def test_a_heading_for_the_whole_reel_stays_to_the_end(studio: Studio, tmp_path: Path) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        response = post_heading(client, source, {**HEADING, "seconds": None})
        job = wait_for_status(client, response.json()["id"], {"done", "failed"})
        reel = tmp_path / "reel.mp4"
        reel.write_bytes(client.get(f"/api/jobs/{job['id']}/video").content)
    assert pixel(reel, 1.8, 540, 300)[0] > 180


@requires_libass
def test_changing_only_the_heading_repeats_nothing_else(studio: Studio) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        finish_edit(client, source, clean="true")
        before = (studio.detector.frames, studio.inpainter.calls)
        response = post_heading(
            client,
            source,
            HEADING,
        )
        job = wait_for_status(client, response.json()["id"], {"done", "failed"})
    assert job["status"] == "done", job["error"]
    assert len(studio.transcriber.calls) == 1
    assert (studio.detector.frames, studio.inpainter.calls) == before


@pytest.mark.parametrize(
    "heading",
    [
        "not json",
        json.dumps({**HEADING, "text": "   "}),
        json.dumps({**HEADING, "text": "x" * 121}),
        json.dumps({**HEADING, "seconds": 0}),
        json.dumps({**HEADING, "place": "bottom"}),
    ],
)
def test_refuses_a_heading_it_cannot_show(studio: Studio, heading: str) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        response = post_heading(client, source, heading)
    assert response.status_code == 422


def test_a_heading_needs_its_picture(studio: Studio) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        response = post_edit(client, source, heading=json.dumps(HEADING))
    assert response.status_code == 422


def own_video(tmp_path: Path, seconds: float = 2, volume: float = 1.0) -> Path:
    path = tmp_path / "mine.mp4"
    subprocess.run(
        [
            *("ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi"),
            *("-i", f"testsrc=size=36x64:rate=30:duration={seconds}"),
            *("-f", "lavfi", "-i", f"sine=frequency=330:duration={seconds},volume={volume}"),
            *("-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)),
        ],
        check=True,
    )
    return path


def upload_own(client: TestClient, video: Path) -> str:
    response = client.post("/api/sources", files={"video": ("mine.mp4", video.read_bytes())})
    job = wait_for_status(client, response.json()["id"], {"done", "failed"})
    assert job["status"] == "done", job["error"]
    return str(job["id"])


def reel_of(client: TestClient, job: dict[str, Any], target: Path) -> Path:
    target.write_bytes(client.get(f"/api/jobs/{job['id']}/video").content)
    return target


def length_of(video: Path) -> float:
    return float(
        subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "csv=p=0",
                str(video),
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )


@requires_libass
def test_puts_my_video_after_the_quote_with_a_crossfade(studio: Studio, tmp_path: Path) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        mine = upload_own(client, own_video(tmp_path))
        job = finish_edit(client, source, own_video=mine)
        reel = reel_of(client, job, tmp_path / "reel.mp4")
        restored = client.get("/api/editor").json()
    assert (job["own_video"], job["own_place"], job["crossfade"]) == (mine, "end", True)
    assert restored["own_video"] == mine
    assert frame_size(reel) == (1080, 1920)
    assert length_of(reel) == pytest.approx(2 + 2 - 0.25, abs=0.15)
    assert studio.transcriber.calls == ["auto", "en"]


@requires_libass
def test_puts_my_video_first_without_a_crossfade(studio: Studio, tmp_path: Path) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        mine = upload_own(client, own_video(tmp_path, seconds=1))
        job = finish_edit(client, source, own_video=mine, own_place="start", crossfade="false")
        reel = reel_of(client, job, tmp_path / "reel.mp4")
    assert length_of(reel) == pytest.approx(3, abs=0.15)


@requires_libass
def test_both_parts_sound_equally_loud(studio: Studio, tmp_path: Path) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        mine = upload_own(client, own_video(tmp_path, seconds=2, volume=0.05))
        job = finish_edit(client, source, own_video=mine, crossfade="false")
        reel = reel_of(client, job, tmp_path / "reel.mp4")
    sound = read_sound(reel)[0]
    half = len(sound) // 2
    quote, mine_part = (
        sound[int(half * 0.2) : int(half * 0.8)],
        sound[int(half * 1.2) : int(half * 1.8)],
    )
    loudness = [20 * np.log10(np.sqrt(np.mean(part**2))) for part in (quote, mine_part)]
    assert abs(loudness[0] - loudness[1]) < 3


@requires_libass
def test_moving_my_video_repeats_nothing_else(studio: Studio, tmp_path: Path) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        mine = upload_own(client, own_video(tmp_path))
        finish_edit(client, source, own_video=mine, clean="true")
        before = (studio.detector.frames, studio.inpainter.calls)
        finish_edit(client, source, own_video=mine, clean="true", own_place="start")
        finish_edit(client, source, own_video=mine, clean="true", crossfade="false")
    assert studio.transcriber.calls == ["auto", "en"]
    assert (studio.detector.frames, studio.inpainter.calls) == before


@requires_libass
def test_trims_my_video_to_the_chosen_piece(studio: Studio, tmp_path: Path) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        mine = upload_own(client, own_video(tmp_path, seconds=3))
        job = finish_edit(client, source, own_video=mine, own_start="0.5", own_end="2")
        reel = reel_of(client, job, tmp_path / "reel.mp4")
        again = finish_edit(client, source, own_video=mine, own_start="0.5", own_end="2.5")
    assert (job["own_start"], job["own_end"]) == (0.5, 2)
    assert length_of(reel) == pytest.approx(2 + 1.5 - 0.25, abs=0.15)
    assert again["own_end"] == 2.5
    assert studio.transcriber.calls == ["auto", "en", "en"]


def test_refuses_a_wrong_piece_of_my_video(studio: Studio, tmp_path: Path) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        mine = upload_own(client, own_video(tmp_path))
        response = post_edit(client, source, own_video=mine, own_start="2", own_end="1")
    assert response.status_code == 422


BAR = {**HEADING, "place": "bar", "band": 288, "bar": "dark", "seconds": None}


def clear_layer() -> bytes:
    kept = io.BytesIO()
    Image.new("RGBA", (1080, 1920), (0, 0, 0, 0)).save(kept, "PNG")
    return kept.getvalue()


def post_bar(
    client: TestClient, source: str, heading: dict[str, Any], **extra: str
) -> dict[str, Any]:
    response = client.post(
        "/api/edits",
        data={
            "source_job": source,
            "start": "0",
            "end": "2",
            "heading": json.dumps(heading),
            **extra,
        },
        files={"heading_layer": ("heading.png", clear_layer(), "image/png")},
    )
    assert response.status_code == 202, response.text
    job = wait_for_status(client, response.json()["id"], {"done", "failed"})
    assert job["status"] == "done", job["error"]
    return job


@requires_libass
@pytest.mark.parametrize("frame", ["fit", "fill"])
def test_a_title_bar_keeps_the_video_below_it(studio: Studio, tmp_path: Path, frame: str) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        job = post_bar(client, source, BAR, frame=frame)
        reel = reel_of(client, job, tmp_path / "reel.mp4")
    assert job["heading"]["place"] == "bar"
    assert max(pixel(reel, 0.5, 540, 150)) < 40
    assert max(pixel(reel, 0.5, 540, 290 + 300)) > 40


@requires_libass
def test_my_video_also_sits_below_the_title_bar(studio: Studio, tmp_path: Path) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        mine = upload_own(client, own_video(tmp_path))
        job = post_bar(client, source, BAR, own_video=mine, crossfade="false")
        reel = reel_of(client, job, tmp_path / "reel.mp4")
    assert max(pixel(reel, 3, 540, 150)) < 40
    assert max(pixel(reel, 3, 540, 900)) > 40


@requires_libass
def test_changing_the_title_bar_repeats_nothing_else(studio: Studio) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        finish_edit(client, source, clean="true", frame="face")
        before = (studio.detector.frames, studio.inpainter.calls, studio.faces.frames)
        post_bar(client, source, BAR, clean="true", frame="face")
        post_bar(client, source, {**BAR, "bar": "blur", "band": 340}, clean="true", frame="face")
        post_bar(client, source, {**HEADING, "offset": 0.7}, clean="true", frame="face")
    assert len(studio.transcriber.calls) == 1
    assert (studio.detector.frames, studio.inpainter.calls, studio.faces.frames) == before


def test_refuses_an_unknown_own_video(studio: Studio) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        response = post_edit(client, source, own_video="nope")
    assert response.status_code == 404


def test_the_project_keeps_my_video(tmp_path: Path) -> None:
    project = EditorProject(tmp_path)
    project.add("source1", "edit1", "mine1")
    assert project.owns(tmp_path / "mine1.mp4")
    assert not project.owns(tmp_path / "other.mp4")


@requires_libass
def test_another_piece_is_made_from_scratch(studio: Studio) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        finish_edit(client, source, clean="true")
        studio.detector.frames = 0
        finish_edit(client, source, clean="true", end="1.5")
    assert len(studio.transcriber.calls) == 2
    assert studio.detector.frames > 0


@requires_libass
def test_a_new_reel_erases_the_current_one(studio: Studio) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        job = finish_edit(client, source, clean="true", text="Stay positive.")
        assert client.post("/api/editor/new").status_code == 204
        assert client.get("/api/editor").json() is None
        erased = client.get(f"/api/jobs/{job['id']}").json()
        assert (erased["status"], erased["error"]) == (
            "failed",
            "Этот ролик удален, потому что начат новый",
        )
        assert [path for path in studio.work_dir.iterdir() if path.name != "jobs"] == []
        finish_edit(client, finish_download(client)["id"])


def test_a_new_reel_is_fine_when_there_is_none(studio: Studio) -> None:
    with studio.open() as client:
        assert client.get("/api/editor").json() is None
        assert client.post("/api/editor/new").status_code == 204


@requires_libass
def test_another_video_does_not_replace_the_reel_silently(studio: Studio) -> None:
    with studio.open() as client:
        job = finish_edit(client, finish_download(client)["id"])
        response = post_edit(client, finish_download(client)["id"])
        assert response.status_code == 409
        assert client.get("/api/editor").json()["id"] == job["id"]


def test_a_reel_in_work_is_not_erased(studio: Studio) -> None:
    gate = threading.Event()
    studio.transcriber.gate = gate
    with studio.open() as client:
        post_edit(client, finish_download(client)["id"])
        assert client.post("/api/editor/new").status_code == 409
        gate.set()


@requires_libass
def test_a_reel_being_published_is_not_erased(studio: Studio) -> None:
    gate = threading.Event()
    with studio.open(publisher=FakePublisher(gate=gate)) as client:
        job = finish_edit(client, finish_download(client)["id"], end="3")
        published = client.post(f"/api/jobs/{job['id']}/publish", data={"target": "reels"})
        assert published.status_code == 202, published.text
        assert client.post("/api/editor/new").status_code == 409
        gate.set()


@requires_libass
def test_an_interrupted_edit_keeps_its_settings(studio: Studio) -> None:
    with studio.open() as client:
        job = finish_edit(client, finish_download(client)["id"])
    stored = FileTable(studio.work_dir / "jobs")
    stored[job["id"]] = stored[job["id"]].replace('"status":"done"', '"status":"processing"')
    with studio.open() as client:
        restored = client.get("/api/editor").json()
    assert restored["status"] == "failed"
    assert restored["clip_end"] == 2


def test_file_table_refuses_unsafe_names(tmp_path: Path) -> None:
    table = FileTable(tmp_path)
    assert table.get("../secret") is None
    with pytest.raises(KeyError):
        table["../secret"] = "text"


def test_erasing_loads_fresh_files_and_saves_the_result(tmp_path: Path) -> None:
    steps: list[str] = []

    def load() -> None:
        steps.append("load")
        (tmp_path / "edit1.mp4").write_bytes(b"video")

    project = EditorProject(tmp_path, load, lambda: steps.append("save"))
    project.add("source1", "edit1")
    project.erase()
    assert steps == ["load", "save"]
    assert list(tmp_path.iterdir()) == []


def test_daily_cleanup_keeps_the_current_reel(tmp_path: Path) -> None:
    project = EditorProject(tmp_path)
    project.add("source1", "edit1")
    for name in ("source1.mp4", "edit1.mp4", "edit1.music.m4a", "other.mp4"):
        (tmp_path / name).write_bytes(b"x")
    assert remove_older_than(tmp_path, 0, time.time() + 10, project.owns) == 1
    assert not (tmp_path / "other.mp4").exists()


@requires_libass
def test_a_forgotten_reel_does_not_block_a_new_one(studio: Studio) -> None:
    with studio.open() as client:
        job = finish_edit(client, finish_download(client)["id"])
        (studio.work_dir / "jobs" / f"{job['id']}.json").unlink()
        assert client.get("/api/editor").json() is None
        fresh = finish_edit(client, finish_download(client)["id"])
        assert client.get("/api/editor").json()["id"] == fresh["id"]


def upload_source(client: TestClient, name: str, content: bytes) -> dict[str, Any]:
    response = client.post("/api/sources", files={"video": (name, content)})
    assert response.status_code == 202, response.text
    return wait_for_status(client, response.json()["id"], {"done", "failed"})


@requires_libass
def test_makes_a_reel_from_an_uploaded_file(studio: Studio, make_media: MakeMedia) -> None:
    content = make_media("phone.mov", seconds=3).read_bytes()
    with studio.open() as client:
        source = upload_source(client, "IMG_1769.MOV", content)
        assert (source["status"], source["title"]) == ("done", "IMG_1769")
        video = client.get(f"/api/jobs/{source['id']}/video")
        assert video.headers["content-type"] == "video/mp4"
        finish_edit(client, source["id"])
        assert client.get("/api/editor").json()["source_job"] == source["id"]
        assert len(list(studio.work_dir.glob("*.*"))) == 3


def test_explains_a_broken_uploaded_file(studio: Studio) -> None:
    with studio.open() as client:
        source = upload_source(client, "broken.mp4", b"not a video")
        rejected = client.post("/api/sources", files={"video": ("song.mp3", b"x")})
    assert (source["status"], source["error"]) == ("failed", UNREADABLE_VIDEO_MESSAGE)
    assert rejected.status_code == 415
