from pathlib import Path

import pytest

from app.audio import extract_audio
from app.config import Settings
from app.transcription import WhisperTranscriber, pick_model
from tests.conftest import MakeMedia


def test_pick_model_uses_large_model_for_armenian() -> None:
    settings = Settings()
    assert pick_model("hy", settings) == "large-v3"
    assert pick_model("ru", settings) == "turbo"
    assert pick_model("en", settings) == "turbo"


def test_pick_model_respects_settings() -> None:
    settings = Settings(model_default="small", model_hy="medium")
    assert pick_model("hy", settings) == "medium"
    assert pick_model("ru", settings) == "small"


@pytest.mark.slow
def test_whisper_returns_no_text_for_silence(make_media: MakeMedia, tmp_path: Path) -> None:
    audio = tmp_path / "a.wav"
    extract_audio(make_media("s.mp4", silent=True, seconds=3), audio)
    progress: list[float] = []
    transcript = WhisperTranscriber(Settings()).transcribe(audio, "ru", progress.append)
    assert transcript.segments == []
    assert progress[-1] == 1.0
