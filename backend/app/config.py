import sys
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.schemas import TextReader

DiarizationDevice = Literal["auto", "cpu", "mps", "cuda"]


def default_text_readers() -> list[TextReader]:
    return ["vision", "rapid"] if sys.platform == "darwin" else ["rapid"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VT_", env_file=".env", extra="ignore")

    model_default: str = "turbo"
    model_hy: str = "large-v3"
    device: Literal["auto", "cpu", "cuda"] = "auto"
    compute_type: str = "auto"
    max_upload_mb: int = 2048
    work_dir: Path = Path("data")
    cors_origins: list[str] = ["http://localhost:5173"]
    frontend_dist: Path | None = None
    hf_token: str | None = None
    diarization_model: str = "pyannote/speaker-diarization-community-1"
    diarization_device: DiarizationDevice = "auto"
    ollama_url: str = "http://localhost:11434"
    translation_model: str = "translategemma:12b"
    ffmpeg_render: str = "ffmpeg"
    tts_model: Path = Path("models/kokoro/kokoro-v1.0.onnx")
    tts_voices: Path = Path("models/kokoro/voices-v1.0.bin")
    voice_cache_dir: Path = Path("models/voices")
    chatterbox_python: Path = Path(".venv-tts/bin/python")
    lama_model: Path = Path("models/lama/big-lama.pt")
    face_model: Path = Path("models/yunet/face_detection_yunet_2023mar.onnx")
    text_readers: list[TextReader] = Field(default_factory=default_text_readers, min_length=1)
    login: str = ""
    password: SecretStr = SecretStr("")
    session_key: SecretStr = SecretStr("")
    clear_work_dir: bool = True
    instagram_token: SecretStr = SecretStr("")
    ga_key: SecretStr = SecretStr("")
    ga_property_id: str = ""
    ga_site: str = ""

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
