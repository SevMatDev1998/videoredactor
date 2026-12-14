import subprocess
import wave
from pathlib import Path

import numpy as np
import numpy.typing as npt

SAMPLE_RATE = 16000


class AudioExtractionError(Exception):
    pass


def piece_args(start: float | None, duration: float | None) -> list[str]:
    seek = ["-ss", str(start)] if start is not None else []
    length = ["-t", str(duration)] if duration is not None else []
    return [*seek, *length]


def extract_audio(
    source: Path, target: Path, start: float | None = None, duration: float | None = None
) -> None:
    command = [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        *piece_args(start, duration),
        "-i",
        str(source),
        "-map",
        "0:a:0",
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-c:a",
        "pcm_s16le",
        str(target),
    ]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode == 0:
        return
    target.unlink(missing_ok=True)
    lines = result.stderr.strip().splitlines()
    raise AudioExtractionError(lines[-1] if lines else "ffmpeg failed")


def read_wav(path: Path) -> npt.NDArray[np.float32]:
    with wave.open(str(path), "rb") as wav:
        frames = wav.readframes(wav.getnframes())
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
