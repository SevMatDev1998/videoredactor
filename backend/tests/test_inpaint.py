import subprocess
from pathlib import Path

import numpy as np
import pytest

from app.config import Settings
from app.inpaint import LamaInpainter
from tests.test_cleanup import HEIGHT, WIDTH

LAMA = Settings(_env_file=None).lama_model  # type: ignore[call-arg]


def frame_at(video: Path, seconds: float) -> np.ndarray:
    raw = subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-ss", str(seconds), "-i", str(video)),
            *("-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"),
        ],
        capture_output=True,
        check=True,
    ).stdout
    return np.frombuffer(raw, np.uint8).reshape(HEIGHT, WIDTH)


def streams(video: Path) -> list[str]:
    return subprocess.run(
        [
            *("ffprobe", "-v", "error", "-show_entries", "stream=codec_type"),
            *("-of", "csv=p=0", str(video)),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()


@pytest.mark.skipif(not LAMA.is_file(), reason="LaMa model is not downloaded")
def test_lama_paints_over_text_with_the_background() -> None:
    yy, xx = np.mgrid[0:240, 0:320]
    image = np.stack([xx * 0.6, yy * 0.8, np.full_like(xx, 90)], axis=2).astype(np.uint8)
    image[100:130, 60:260] = 255
    mask = np.zeros((240, 320), bool)
    mask[96:134, 56:264] = True

    result = LamaInpainter(LAMA).fill(image, mask)

    assert result.shape == image.shape
    assert result[100:130, 60:260].mean() < 200
    assert np.array_equal(result[~mask], image[~mask])
