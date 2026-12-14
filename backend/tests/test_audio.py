from pathlib import Path

import pytest

from app.audio import SAMPLE_RATE, AudioExtractionError, extract_audio, read_wav
from tests.conftest import MakeMedia


def test_extract_audio_writes_wav(make_media: MakeMedia, tmp_path: Path) -> None:
    target = tmp_path / "a.wav"
    extract_audio(make_media("v.mp4"), target)
    assert target.read_bytes()[:4] == b"RIFF"


def test_extract_audio_fails_without_audio_track(make_media: MakeMedia, tmp_path: Path) -> None:
    target = tmp_path / "a.wav"
    with pytest.raises(AudioExtractionError):
        extract_audio(make_media("v.mp4", audio=False), target)
    assert not target.exists()


def test_extract_audio_fails_on_corrupt_file(tmp_path: Path) -> None:
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    target = tmp_path / "a.wav"
    with pytest.raises(AudioExtractionError):
        extract_audio(bad, target)
    assert not target.exists()


def test_extract_audio_cuts_requested_piece(make_media: MakeMedia, tmp_path: Path) -> None:
    target = tmp_path / "a.wav"
    extract_audio(make_media("long.mp4", seconds=6), target, start=2, duration=1.5)
    assert len(read_wav(target)) / SAMPLE_RATE == pytest.approx(1.5, abs=0.05)
