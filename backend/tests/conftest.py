import subprocess
import threading
from collections.abc import Callable
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
from fastapi import UploadFile

from app.cleanup import Box
from app.diarization import SpeakerTurn
from app.instagram import InstagramError
from app.schemas import (
    DownloadMode,
    InstagramAccount,
    InstagramPost,
    Language,
    PublishTarget,
    Segment,
    Span,
    TargetLanguage,
    Voice,
)
from app.separation import Sound
from app.transcription import ProgressCallback, TranscribedSegment, Transcript
from app.tts import Phrase, SpeechError, ignore_progress, write_wav
from app.youtube import Downloaded, DownloadError, Progress

MakeMedia = Callable[..., Path]

FFMPEG_FULL = Path("/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg")
RENDER_FFMPEG = str(FFMPEG_FULL) if FFMPEG_FULL.exists() else "ffmpeg"


def has_libass(ffmpeg: str) -> bool:
    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True, check=False
    )
    return any(line.split()[1:2] == ["ass"] for line in result.stdout.splitlines())


requires_libass = pytest.mark.skipif(not has_libass(RENDER_FFMPEG), reason="ffmpeg without libass")


class FakeTranscriber:
    def __init__(
        self,
        segments: list[Segment],
        detected: str = "ru",
        error: Exception | None = None,
        gate: threading.Event | None = None,
    ) -> None:
        self.segments = segments
        self.detected = detected
        self.error = error
        self.gate = gate
        self.calls: list[Language] = []

    def transcribe(
        self, audio: Path, language: Language, on_progress: ProgressCallback
    ) -> Transcript:
        self.calls.append(language)
        if self.gate:
            self.gate.wait(timeout=5)
        if self.error:
            raise self.error
        on_progress(0.5)
        on_progress(1.0)
        segments = [
            TranscribedSegment(
                start=seg.start,
                end=seg.end,
                text=seg.text,
                words=[Span(start=seg.start, end=seg.end, text=seg.text)],
            )
            for seg in self.segments
        ]
        return Transcript(detected_language=self.detected, segments=segments)


class FakeDiarizer:
    def __init__(self, turns: list[SpeakerTurn]) -> None:
        self.turns = turns
        self.calls = 0

    def diarize(self, audio: Path) -> list[SpeakerTurn]:
        self.calls += 1
        return self.turns


class FakeTranslator:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls = 0

    def translate(self, text: str, source: str, target: TargetLanguage) -> str:
        self.calls += 1
        if self.error:
            raise self.error
        return f"[{source}>{target}] {text}"


class FakeSpeaker:
    def __init__(self, error: SpeechError | None = None) -> None:
        self.error = error
        self.calls: list[tuple[str, Voice]] = []

    def speak(self, text: str, voice: Voice, target: Path) -> None:
        self.calls.append((text, voice))
        if self.error:
            raise self.error
        tone = np.sin(np.linspace(0, 880 * np.pi, 24000)).astype(np.float32) * 0.3
        write_wav(tone, 24000, target)

    def speak_all(
        self, phrases: list[Phrase], voice: Voice, on_progress: ProgressCallback = ignore_progress
    ) -> None:
        for done, (text, target) in enumerate(phrases, 1):
            self.speak(text, voice, target)
            on_progress(done / len(phrases))


def upload(name: str, data: bytes) -> UploadFile:
    return UploadFile(file=BytesIO(data), filename=name)


@pytest.fixture
def make_media(tmp_path_factory: pytest.TempPathFactory) -> MakeMedia:
    media_dir = tmp_path_factory.mktemp("media")

    def make(
        name: str,
        *,
        audio: bool = True,
        silent: bool = False,
        seconds: int = 1,
        size: str = "64x64",
    ) -> Path:
        path = media_dir / name
        video = ["-f", "lavfi", "-i", f"testsrc=size={size}:rate=5:duration={seconds}"]
        sound_source = "anullsrc=r=16000:cl=mono" if silent else "sine=frequency=440"
        sound = ["-f", "lavfi", "-t", str(seconds), "-i", sound_source] if audio else []
        codecs = ["-c:v", "mpeg4"] + (["-c:a", "aac"] if audio else [])
        subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-y", *video, *sound, *codecs, "-shortest", str(path)],
            check=True,
        )
        return path

    return make


@pytest.fixture
def image(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("images") / "face.png"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=400x300",
            "-frames:v",
            "1",
            str(path),
        ],
        check=True,
    )
    return path


class FakeDownloader:
    def __init__(
        self,
        source: Path | None = None,
        error: DownloadError | None = None,
        sharp: Path | None = None,
        sharp_error: DownloadError | None = None,
    ) -> None:
        self.source = source
        self.error = error
        self.sharp = sharp
        self.sharp_error = sharp_error
        self.calls: list[tuple[str, DownloadMode]] = []
        self.pieces: list[tuple[str, float, float]] = []

    def download(
        self, url: str, mode: DownloadMode, target: Path, progress: Progress
    ) -> Downloaded:
        self.calls.append((url, mode))
        if self.error:
            raise self.error
        progress(0.5)
        target.write_bytes(self.source.read_bytes() if self.source else b"audio")
        return Downloaded("Me at the zoo: part 1/2", 1080 if self.sharp else None)

    def download_piece(self, url: str, start: float, end: float, target: Path) -> None:
        self.pieces.append((url, start, end))
        if self.sharp_error:
            raise self.sharp_error
        target.write_bytes(self.sharp.read_bytes() if self.sharp else b"")


class FakeTextDetector:
    def __init__(self, text: str = "Follow") -> None:
        self.text = text
        self.frames = 0

    def detect(self, image: Path) -> list[Box]:
        self.frames += 1
        return [Box(0.1, 0.7, 0.4, 0.1, self.text)] if self.frames <= 2 else []


class FakeFaceDetector:
    def __init__(self) -> None:
        self.frames = 0

    def detect(self, image: Path) -> list[Box]:
        self.frames += 1
        return [Box(0.6, 0.2, 0.2, 0.3)]


class GrayInpainter:
    def __init__(self) -> None:
        self.calls = 0

    def fill(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
        self.calls += 1
        result = image.copy()
        result[mask] = 128
        return result


class QuarterSeparator:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.blocks: list[int] = []
        self.share = 0.25

    def voice(self, mix: Sound) -> Sound:
        self.blocks.append(mix.shape[1])
        if self.error:
            raise self.error
        return mix * np.float32(self.share)


class FakePublisher:
    def __init__(
        self,
        error: InstagramError | None = None,
        link: str | None = "https://www.instagram.com/reel/abc/",
        gate: threading.Event | None = None,
    ) -> None:
        self.error = error
        self.link = link
        self.gate = gate
        self.calls: list[tuple[str, PublishTarget, str]] = []

    def account(self) -> InstagramAccount:
        if self.error:
            raise self.error
        return InstagramAccount(id="17", username="lume")

    def posts(self) -> list[InstagramPost]:
        if self.error:
            raise self.error
        link = "https://www.instagram.com/reel/abc/"
        return [InstagramPost(id="m1", permalink=link, timestamp="2026-12-15T20:01:19+0000")]

    def publish(
        self, video: Path, target: PublishTarget, caption: str, on_progress: ProgressCallback
    ) -> str | None:
        self.calls.append((video.name, target, caption))
        on_progress(0.5)
        if self.gate:
            self.gate.wait(timeout=5)
        if self.error:
            raise self.error
        return self.link
