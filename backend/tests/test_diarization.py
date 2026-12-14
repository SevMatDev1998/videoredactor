import shutil
import subprocess
from pathlib import Path

import pytest

from app.config import Settings
from app.diarization import PyannoteDiarizer, SpeakerTurn, assign_speakers, resolve_device
from app.schemas import Segment, Span
from app.transcription import TranscribedSegment


def segment(start: float, end: float, words: list[tuple[float, float, str]]) -> TranscribedSegment:
    spans = [Span(start=s, end=e, text=t) for s, e, t in words]
    return TranscribedSegment(
        start=start, end=end, text="".join(w.text for w in spans).strip(), words=spans
    )


def turn(start: float, end: float, speaker: str) -> SpeakerTurn:
    return SpeakerTurn(start=start, end=end, speaker=speaker)


def test_without_turns_keeps_segments_and_no_speaker() -> None:
    segs = [segment(0, 1, [(0, 0.5, " Привет"), (0.5, 1, " мир")])]
    assert assign_speakers(segs, []) == [Segment(start=0, end=1, text="Привет мир", speaker=None)]


def test_single_speaker_segment_gets_number() -> None:
    segs = [segment(0, 1, [(0, 0.5, " Привет"), (0.5, 1, " мир")])]
    result = assign_speakers(segs, [turn(0, 2, "SPEAKER_00")])
    assert result == [Segment(start=0, end=1, text="Привет мир", speaker=1)]


def test_segment_is_split_where_speaker_changes() -> None:
    segs = [segment(0, 1.5, [(0, 0.5, " Привет,"), (0.6, 0.8, " как"), (1.0, 1.5, " Хорошо")])]
    turns = [turn(0, 0.9, "SPEAKER_00"), turn(0.9, 2, "SPEAKER_01")]
    assert assign_speakers(segs, turns) == [
        Segment(start=0, end=0.8, text="Привет, как", speaker=1),
        Segment(start=1.0, end=1.5, text="Хорошо", speaker=2),
    ]


def test_speakers_numbered_by_first_appearance() -> None:
    segs = [segment(0, 1, [(0, 1, " a")]), segment(1, 2, [(1, 2, " b")])]
    turns = [turn(0, 1, "SPEAKER_03"), turn(1, 2, "SPEAKER_00")]
    assert [s.speaker for s in assign_speakers(segs, turns)] == [1, 2]


def test_word_outside_turns_goes_to_nearest_speaker() -> None:
    segs = [segment(0, 3, [(0, 0.5, " a"), (2.6, 3, " b")])]
    turns = [turn(0, 1, "SPEAKER_00"), turn(1.2, 2.5, "SPEAKER_01")]
    assert [s.speaker for s in assign_speakers(segs, turns)] == [1, 2]


def test_segment_without_words_uses_segment_overlap() -> None:
    segs = [
        TranscribedSegment(start=0, end=1, text="раз", words=[]),
        TranscribedSegment(start=1, end=3, text="тест", words=[]),
    ]
    turns = [turn(0, 1.5, "SPEAKER_00"), turn(1.5, 3, "SPEAKER_01")]
    assert assign_speakers(segs, turns) == [
        Segment(start=0, end=1, text="раз", speaker=1),
        Segment(start=1, end=3, text="тест", speaker=2),
    ]


def test_auto_device_prefers_cuda_then_mps(monkeypatch: pytest.MonkeyPatch) -> None:
    import torch

    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: True)
    assert resolve_device("auto") == "mps"
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    assert resolve_device("auto") == "cuda"
    assert resolve_device("cpu") == "cpu"


DIALOG = [
    ("Milena", "Привет! Как у тебя дела сегодня?"),
    ("Daniel", "Hello. I am fine, thank you very much."),
    ("Milena", "Отлично. Тогда давай начнем работу над проектом."),
    ("Daniel", "Sure, let us start right now."),
]


def synthesize_dialog(tmp_path: Path) -> Path:
    inputs: list[str] = []
    for index, (voice, text) in enumerate(DIALOG):
        aiff = tmp_path / f"{index}.aiff"
        subprocess.run(["say", "-v", voice, "-o", str(aiff), text], check=True)
        inputs += ["-i", str(aiff)]
    pause = "aevalsrc=0:d=0.7:s=22050"
    chain = "".join(f"[{i}:a][p{i}]" for i in range(len(DIALOG)))
    pauses = ";".join(f"{pause}[p{i}]" for i in range(len(DIALOG)))
    audio = tmp_path / "dialog.wav"
    graph = f"{pauses};{chain}concat=n={len(DIALOG) * 2}:v=0:a=1"
    subprocess.run(
        [
            *["ffmpeg", "-loglevel", "error", *inputs, "-filter_complex", graph],
            *["-ar", "16000", "-ac", "1", str(audio)],
        ],
        check=True,
    )
    return audio


@pytest.mark.slow
def test_pyannote_separates_two_voices(tmp_path: Path) -> None:
    settings = Settings()
    if not settings.hf_token or not shutil.which("say"):
        pytest.skip("needs VT_HF_TOKEN and macOS say")
    turns = PyannoteDiarizer(settings).diarize(synthesize_dialog(tmp_path))
    first, second, *rest = [turn.speaker for turn in turns if turn.end - turn.start > 0.5]
    assert first != second
    assert rest == [first, second]
