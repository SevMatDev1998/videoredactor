import subprocess
from pathlib import Path

import numpy as np
import pytest

from app.config import Settings
from app.inpaint import LamaInpainter, fill_frame, inpaint_video, pixel_groups
from app.schemas import Area, Region
from tests.conftest import GrayInpainter
from tests.test_cleanup import FPS, HEIGHT, WIDTH, encode, moving_frames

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


def test_pixel_groups_keep_touching_areas_together_and_skip_others() -> None:
    areas = [
        Area(x=0.1, y=0.8, w=0.2, h=0.1, start=0, end=1),
        Area(x=0.25, y=0.8, w=0.3, h=0.1, start=0, end=1),
        Area(x=0.8, y=0.0, w=0.1, h=0.1, start=0, end=1),
        Area(x=0.5, y=0.5, w=0.1, h=0.1, start=2, end=3),
    ]
    assert pixel_groups(areas, 0.5, 1000, 500) == [
        [(100, 400, 300, 450), (250, 400, 550, 450)],
        [(800, 0, 900, 50)],
    ]


def test_fill_frame_paints_only_the_text_not_the_space_between(tmp_path: Path) -> None:
    frame = np.zeros((200, 200, 3), np.uint8)
    top = (20, 20, 180, 30)
    side = (20, 30, 30, 180)

    result = fill_frame(frame, [[top, side]], GrayInpainter())

    assert result[25, 100].tolist() == [128, 128, 128]
    assert result[100, 25].tolist() == [128, 128, 128]
    assert result[100, 100].tolist() == [0, 0, 0]


def test_inpaint_video_fills_only_where_and_when_text_is(tmp_path: Path) -> None:
    source = encode(moving_frames(2, logo=True), tmp_path / "in.mp4")
    target = tmp_path / "out.mp4"
    logo = Region(
        kind="logo", x=268 / WIDTH, y=8 / HEIGHT, w=44 / WIDTH, h=34 / HEIGHT, start=0, end=1
    )
    seen: list[float] = []
    inpainter = GrayInpainter()

    inpaint_video(source, [logo], target, inpainter, seen.append)

    assert streams(target) == ["video", "audio"]
    assert inpainter.calls == FPS
    assert frame_at(target, 0.5)[18:32, 280:300].mean() == pytest.approx(128, abs=12)
    assert frame_at(target, 1.5)[18:32, 280:300].mean() < 40
    assert seen[-1] == 1.0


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
