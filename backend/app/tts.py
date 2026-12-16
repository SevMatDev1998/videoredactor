import shutil
import subprocess
import tempfile
import threading
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Literal, NamedTuple, Protocol

import numpy as np
import numpy.typing as npt

from app.config import Settings
from app.schemas import Voice
from app.transcription import ProgressCallback

Engine = Literal["kokoro", "chatterbox"]

VOICES: dict[Voice, tuple[Engine, str]] = {
    "kokoro-female": ("kokoro", "af_heart"),
    "kokoro-male": ("kokoro", "am_michael"),
    "chatterbox-female": ("chatterbox", "af_heart"),
    "chatterbox-male": ("chatterbox", "am_michael"),
}
REFERENCE_TEXT = (
    "Every morning I take a short walk before work. It clears my head, and I come back with "
    "better ideas than when I left. Small habits like this add up over time."
)
SAMPLE_TEXT = "Hi there. This is how my voice sounds. Small steps every day lead to big changes."
SILENCE_BEFORE_MS = 500
SILENCE_AFTER_SECONDS = 1.0
CHATTERBOX_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "chatterbox_say.py"
CHATTERBOX_DONE = "chatterbox: line done"

Samples = npt.NDArray[np.float32]


class Phrase(NamedTuple):
    text: str
    target: Path


def ignore_progress(_: float) -> None:
    pass


def ignore_line(_: str) -> None:
    pass


class CommandRunner(Protocol):
    def __call__(self, command: list[str], on_line: Callable[[str], None] = ..., /) -> None: ...


class SpeechError(Exception):
    pass


class Speaker(Protocol):
    def speak(self, text: str, voice: Voice, target: Path) -> None: ...

    def speak_all(
        self, phrases: list[Phrase], voice: Voice, on_progress: ProgressCallback = ignore_progress
    ) -> None: ...


class RawRenderer(Protocol):
    def render(self, text: str, name: str, target: Path) -> None: ...


class KokoroModel(Protocol):
    def create(self, text: str, voice: str, speed: float, lang: str) -> tuple[Samples, int]: ...


def write_wav(samples: Samples, sample_rate: int, target: Path) -> None:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)
    with wave.open(str(target), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm.tobytes())


def run_command(command: list[str], on_line: Callable[[str], None] = ignore_line) -> None:
    if not Path(command[0]).exists() and shutil.which(command[0]) is None:
        raise SpeechError(f"Не найдена программа озвучки: {command[0]}")
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as errors:
        with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=errors, text=True, errors="replace"
        ) as process:
            for line in process.stdout or ():
                on_line(line.rstrip("\n"))
        errors.seek(0)
        lines = errors.read().strip().splitlines()
    if process.returncode != 0:
        raise SpeechError(f"Не удалось озвучить текст: {lines[-1] if lines else 'ошибка модели'}")


def pad_audio(raw: Path, target: Path) -> None:
    run_command(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(raw),
            "-af",
            f"adelay={SILENCE_BEFORE_MS}:all=1,apad=pad_dur={SILENCE_AFTER_SECONDS}",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(target),
        ]
    )


def chatterbox_command(settings: Settings, reference: Path, phrases: list[Phrase]) -> list[str]:
    pairs = [part for text, target in phrases for part in (text, str(target))]
    return [str(settings.chatterbox_python), str(CHATTERBOX_SCRIPT), str(reference), *pairs]


class KokoroEngine:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._model: KokoroModel | None = None
        self._lock = threading.Lock()

    def render(self, text: str, name: str, target: Path) -> None:
        samples, sample_rate = self._load().create(text, voice=name, speed=1.0, lang="en-us")
        write_wav(samples, sample_rate, target)

    def _load(self) -> KokoroModel:
        with self._lock:
            if self._model is None:
                model, voices = self._settings.tts_model, self._settings.tts_voices
                missing = [path for path in (model, voices) if not path.is_file()]
                if missing:
                    raise SpeechError(f"Модель озвучки не найдена: {missing[0]}")
                from kokoro_onnx import Kokoro

                loaded: KokoroModel = Kokoro(str(model), str(voices))
                self._model = loaded
            return self._model


class LocalSpeaker:
    def __init__(
        self,
        settings: Settings,
        kokoro: RawRenderer | None = None,
        run: CommandRunner = run_command,
    ) -> None:
        self._settings = settings
        self._kokoro = kokoro or KokoroEngine(settings)
        self._run = run
        self._reference_lock = threading.Lock()

    def speak(self, text: str, voice: Voice, target: Path) -> None:
        self.speak_all([Phrase(text, target)], voice)

    def speak_all(
        self, phrases: list[Phrase], voice: Voice, on_progress: ProgressCallback = ignore_progress
    ) -> None:
        if not phrases:
            return
        engine, name = VOICES[voice]
        raws = [
            Phrase(text, target.with_name(f"{target.stem}.raw.wav")) for text, target in phrases
        ]
        finished = 0

        def advance() -> None:
            nonlocal finished
            finished += 1
            on_progress(finished / len(phrases))

        def watch(line: str) -> None:
            if line == CHATTERBOX_DONE:
                advance()

        try:
            if engine == "kokoro":
                for text, raw in raws:
                    self._kokoro.render(text, name, raw)
                    advance()
            else:
                reference = self._reference(name)
                self._run(chatterbox_command(self._settings, reference, raws), watch)
            for (_, raw), (_, target) in zip(raws, phrases, strict=True):
                pad_audio(raw, target)
        finally:
            for _, raw in raws:
                raw.unlink(missing_ok=True)

    def _reference(self, name: str) -> Path:
        reference = self._settings.voice_cache_dir / f"reference-{name}.wav"
        with self._reference_lock:
            if not reference.is_file():
                reference.parent.mkdir(parents=True, exist_ok=True)
                partial = reference.with_name(f"{reference.stem}.partial.wav")
                self._kokoro.render(REFERENCE_TEXT, name, partial)
                partial.replace(reference)
        return reference
