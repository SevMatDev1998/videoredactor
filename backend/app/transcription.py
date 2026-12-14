import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, Protocol

from faster_whisper import WhisperModel
from pydantic import BaseModel

from app.audio import read_wav
from app.config import Settings
from app.schemas import Language, Span

ProgressCallback = Callable[[float], None]


class TranscribedSegment(Span):
    words: list[Span]


class Transcript(BaseModel):
    detected_language: str
    segments: list[TranscribedSegment]


class Transcriber(Protocol):
    def transcribe(
        self, audio: Path, language: Language, on_progress: ProgressCallback
    ) -> Transcript: ...


def pick_model(language: str, settings: Settings) -> str:
    return settings.model_hy if language == "hy" else settings.model_default


class WhisperTranscriber:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._models: dict[str, WhisperModel] = {}
        self._lock = threading.Lock()

    def transcribe(
        self, audio: Path, language: Language, on_progress: ProgressCallback
    ) -> Transcript:
        requested = None if language == "auto" else language
        model_name = pick_model(language, self._settings)
        segments, info = self._run(model_name, audio, requested)
        better_model = pick_model(info.language, self._settings)
        if requested is None and better_model != model_name:
            segments, info = self._run(better_model, audio, info.language)
        collected = self._collect(segments, info.duration, on_progress)
        return Transcript(detected_language=info.language, segments=collected)

    def _run(self, model_name: str, audio: Path, language: str | None) -> tuple[Any, Any]:
        model = self._model(model_name)
        samples = read_wav(audio)
        result: tuple[Any, Any] = model.transcribe(
            samples, language=language, vad_filter=True, word_timestamps=True
        )
        return result

    def _model(self, name: str) -> WhisperModel:
        with self._lock:
            if name not in self._models:
                self._models[name] = WhisperModel(
                    name,
                    device=self._settings.device,
                    compute_type=self._settings.compute_type,
                )
            return self._models[name]

    @staticmethod
    def _collect(
        raw_segments: Iterable[Any], duration: float, on_progress: ProgressCallback
    ) -> list[TranscribedSegment]:
        collected: list[TranscribedSegment] = []
        for raw in raw_segments:
            text = raw.text.strip()
            if text:
                words = [Span(start=w.start, end=w.end, text=w.word) for w in raw.words or []]
                collected.append(
                    TranscribedSegment(start=raw.start, end=raw.end, text=text, words=words)
                )
            if duration > 0:
                on_progress(min(raw.end / duration, 1.0))
        on_progress(1.0)
        return collected
