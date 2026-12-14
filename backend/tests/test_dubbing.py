import wave
from pathlib import Path

import numpy as np
import pytest

from app.dubbing import Line, dub, speed_for
from tests.conftest import FakeSpeaker


def loudness(path: Path, start: float, end: float) -> float:
    with wave.open(str(path), "rb") as wav:
        rate = wav.getframerate()
        samples = np.frombuffer(wav.readframes(wav.getnframes()), np.int16)
    part = samples[int(start * rate) : int(end * rate)].astype(np.float32)
    return float(np.abs(part).mean()) if len(part) else 0.0


def length(path: Path) -> float:
    with wave.open(str(path), "rb") as wav:
        return wav.getnframes() / wav.getframerate()


def test_speed_for_fits_long_speech_into_its_slot() -> None:
    assert speed_for(spoken=1.0, slot=2.0) == 1.0
    assert speed_for(spoken=1.0, slot=0.8) == pytest.approx(1.25)
    assert speed_for(spoken=3.0, slot=1.0) == 1.5
    assert speed_for(spoken=1.0, slot=0) == 1.5


def test_dub_places_each_line_at_its_time(tmp_path: Path) -> None:
    speaker = FakeSpeaker()
    target = tmp_path / "voice.wav"
    lines = [Line(start=0.5, end=1.5, text="Hello."), Line(start=3.0, end=3.8, text="Bye.")]

    dub(lines, 5.0, speaker, "kokoro-male", target)

    assert speaker.calls == [("Hello.", "kokoro-male"), ("Bye.", "kokoro-male")]
    assert length(target) == pytest.approx(5.0, abs=0.05)
    assert loudness(target, 0.0, 0.45) < 50
    assert loudness(target, 0.6, 1.4) > 1000
    assert loudness(target, 1.6, 2.9) < 50
    assert loudness(target, 3.1, 3.7) > 1000
    assert loudness(target, 4.1, 5.0) < 50
    assert sorted(p.name for p in tmp_path.iterdir()) == ["voice.wav"]


def test_dub_without_lines_gives_silence(tmp_path: Path) -> None:
    target = tmp_path / "voice.wav"
    dub([], 2.0, FakeSpeaker(), "kokoro-female", target)
    assert length(target) == pytest.approx(2.0, abs=0.05)
    assert loudness(target, 0, 2) < 50
