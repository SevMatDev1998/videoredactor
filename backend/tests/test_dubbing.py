import wave
from pathlib import Path

import numpy as np
import pytest

from app.dubbing import Line, dub, narrate, speed_for
from app.tts import SpeechError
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


def test_narrate_reads_sentences_one_after_another(tmp_path: Path) -> None:
    speaker = FakeSpeaker()
    target = tmp_path / "voice.wav"

    lines = narrate("Hello there. How are you?\n...\nBye", 6.0, speaker, "kokoro-male", target)

    assert [line.text for line in lines] == ["Hello there.", "How are you?", "Bye"]
    assert [text for text, _ in speaker.calls] == ["Hello there.", "How are you?", "Bye"]
    assert [line.start for line in lines] == pytest.approx([0, 1.25, 2.5], abs=0.05)
    assert [line.end for line in lines] == pytest.approx([1, 2.25, 3.5], abs=0.05)
    assert length(target) == pytest.approx(6.0, abs=0.05)
    assert loudness(target, 0.1, 0.9) > 1000
    assert loudness(target, 1.05, 1.2) < 50
    assert loudness(target, 2.6, 3.4) > 1000
    assert loudness(target, 3.7, 6.0) < 50
    assert sorted(p.name for p in tmp_path.iterdir()) == ["voice.wav"]


def test_narrate_speeds_up_to_fit_the_video(tmp_path: Path) -> None:
    target = tmp_path / "voice.wav"
    lines = narrate("One. Two.", 1.8, FakeSpeaker(), "kokoro-male", target)
    assert lines[-1].end == pytest.approx(1.8, abs=0.05)
    assert length(target) == pytest.approx(1.8, abs=0.05)
    assert loudness(target, 1.2, 1.7) > 1000


def test_narrate_refuses_text_that_does_not_fit(tmp_path: Path) -> None:
    with pytest.raises(SpeechError, match="Текст слишком длинный"):
        narrate("One. Two. Three.", 2.0, FakeSpeaker(), "kokoro-male", tmp_path / "voice.wav")
    assert list(tmp_path.iterdir()) == []
