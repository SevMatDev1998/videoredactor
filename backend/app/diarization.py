import threading
from itertools import groupby
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel

from app.audio import SAMPLE_RATE, read_wav
from app.config import DiarizationDevice, Settings
from app.schemas import Segment, Span
from app.transcription import TranscribedSegment

MODEL_ACCESS_ERROR = (
    "Не удалось загрузить модель разметки по говорящим. Проверь VT_HF_TOKEN и доступ к модели"
)


class SpeakerTurn(BaseModel):
    start: float
    end: float
    speaker: str


class Diarizer(Protocol):
    def diarize(self, audio: Path) -> list[SpeakerTurn]: ...


def _overlap(span: Span, turn: SpeakerTurn) -> float:
    return max(0.0, min(span.end, turn.end) - max(span.start, turn.start))


def _distance(span: Span, turn: SpeakerTurn) -> float:
    middle = (span.start + span.end) / 2
    return max(turn.start - middle, middle - turn.end, 0.0)


def _speaker_for(span: Span, turns: list[SpeakerTurn]) -> str | None:
    if not turns:
        return None
    best = max(turns, key=lambda turn: _overlap(span, turn))
    if _overlap(span, best) > 0:
        return best.speaker
    return min(turns, key=lambda turn: _distance(span, turn)).speaker


def assign_speakers(segments: list[TranscribedSegment], turns: list[SpeakerTurn]) -> list[Segment]:
    numbers: dict[str, int] = {}

    def number(label: str | None) -> int | None:
        return None if label is None else numbers.setdefault(label, len(numbers) + 1)

    result: list[Segment] = []
    for seg in segments:
        words = seg.words or [Span(start=seg.start, end=seg.end, text=seg.text)]
        groups = [
            (label, [word for word, _ in group])
            for label, group in groupby(
                ((word, _speaker_for(word, turns)) for word in words), key=lambda pair: pair[1]
            )
        ]
        if len(groups) == 1:
            result.append(
                Segment(start=seg.start, end=seg.end, text=seg.text, speaker=number(groups[0][0]))
            )
            continue
        for label, group_words in groups:
            result.append(
                Segment(
                    start=group_words[0].start,
                    end=group_words[-1].end,
                    text="".join(word.text for word in group_words).strip(),
                    speaker=number(label),
                )
            )
    return result


def resolve_device(name: DiarizationDevice) -> str:
    import torch

    if name != "auto":
        return name
    if torch.cuda.is_available():
        return "cuda"
    return "mps" if torch.backends.mps.is_available() else "cpu"


class PyannoteDiarizer:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._pipeline: Any = None
        self._lock = threading.Lock()

    def diarize(self, audio: Path) -> list[SpeakerTurn]:
        import torch

        waveform = torch.from_numpy(read_wav(audio)).unsqueeze(0)
        output = self._load()({"waveform": waveform, "sample_rate": SAMPLE_RATE})
        return [
            SpeakerTurn(start=turn.start, end=turn.end, speaker=label)
            for turn, _, label in output.exclusive_speaker_diarization.itertracks(yield_label=True)
        ]

    def _load(self) -> Any:
        with self._lock:
            if self._pipeline is None:
                import torch
                from pyannote.audio import Pipeline

                pipeline = Pipeline.from_pretrained(
                    self._settings.diarization_model, token=self._settings.hf_token
                )
                if pipeline is None:
                    raise RuntimeError(MODEL_ACCESS_ERROR)
                pipeline.to(torch.device(resolve_device(self._settings.diarization_device)))
                self._pipeline = pipeline
            return self._pipeline
