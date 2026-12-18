import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.erase import erase_video, glyphs
from app.jobs import JobRunner, JobStore
from app.schemas import Region
from tests.conftest import FakeTranscriber, GrayInpainter
from tests.test_cleanup import FPS, HEIGHT, WIDTH, encode

BOX = (100, 90, 220, 140)
WHITE = np.array([255, 255, 255], np.float32)


def background(index: int, moving: bool) -> np.ndarray:
    yy, xx = np.mgrid[0:HEIGHT, 0:WIDTH]
    shift = index * 6 if moving else 0
    wave = 110 + 60 * np.sin((xx + shift) / 11.0) * np.cos(yy / 15.0)
    return np.repeat(wave[..., None], 3, axis=2).clip(0, 200).astype(np.uint8)


def with_text(frame: np.ndarray) -> np.ndarray:
    picture = Image.fromarray(frame)
    font = ImageFont.load_default(size=34)
    ImageDraw.Draw(picture).text((BOX[0] + 8, BOX[1] + 6), "Time", fill="white", font=font)
    return np.asarray(picture)


def make_video(tmp_path: Path, moving: bool) -> tuple[Path, np.ndarray]:
    clean = np.stack([background(index, moving) for index in range(FPS * 3)])
    frames = clean.copy()
    for index in range(FPS, FPS * 2):
        frames[index] = with_text(clean[index])
    return encode(frames, tmp_path / "in.mp4"), clean


def caption(kind: str = "text") -> Region:
    x0, y0, x1, y1 = BOX
    return Region(
        kind=kind,  # type: ignore[arg-type]
        x=x0 / WIDTH,
        y=y0 / HEIGHT,
        w=(x1 - x0) / WIDTH,
        h=(y1 - y0) / HEIGHT,
        start=0.5,
        end=2.5,
        text="Time",
    )


def decoded(video: Path) -> np.ndarray:
    raw = subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-i", str(video)),
            *("-f", "rawvideo", "-pix_fmt", "rgb24", "-"),
        ],
        capture_output=True,
        check=True,
    ).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, HEIGHT, WIDTH, 3)


def box_of(frames: np.ndarray) -> np.ndarray:
    x0, y0, x1, y1 = BOX
    return frames[..., y0:y1, x0:x1, :].astype(np.float32)


def test_glyphs_cover_the_letters_and_not_the_whole_box() -> None:
    clean = background(0, moving=True)
    frame = with_text(clean)
    inside = np.zeros((HEIGHT, WIDTH), bool)
    x0, y0, x1, y1 = BOX
    inside[y0:y1, x0:x1] = True

    mask = glyphs(frame, inside, WHITE, y1 - y0)

    letters = np.abs(frame.astype(int) - clean).max(axis=2) > 40
    assert mask[letters].all()
    assert mask[inside].mean() < 0.6


def test_glyphs_cover_the_dark_shadow_under_the_letters() -> None:
    clean = background(0, moving=True)
    picture = Image.fromarray(clean)
    font = ImageFont.load_default(size=34)
    draw = ImageDraw.Draw(picture)
    draw.text((BOX[0] + 12, BOX[1] + 10), "Time", fill="black", font=font)
    draw.text((BOX[0] + 8, BOX[1] + 6), "Time", fill="white", font=font)
    frame = np.asarray(picture)
    inside = np.zeros((HEIGHT, WIDTH), bool)
    x0, y0, x1, y1 = BOX
    inside[y0:y1, x0:x1] = True

    mask = glyphs(frame, inside, WHITE, y1 - y0)

    shadow = (frame.max(axis=2) < 20) & inside
    assert shadow.sum() > 50
    assert mask[shadow].mean() > 0.95


def test_letters_on_a_still_picture_get_the_real_background_back(tmp_path: Path) -> None:
    source, clean = make_video(tmp_path, moving=False)
    target = tmp_path / "out.mp4"
    inpainter = GrayInpainter()
    seen: list[float] = []

    erase_video(source, [caption()], target, inpainter, seen.append)

    result = decoded(target)
    assert inpainter.calls == 0
    assert np.abs(box_of(result[FPS + 5]) - box_of(clean[FPS + 5])).mean() < 4
    assert seen == sorted(seen)
    assert seen[-1] == 1.0


def test_frames_without_letters_stay_as_they_were(tmp_path: Path) -> None:
    source, _ = make_video(tmp_path, moving=True)
    target = tmp_path / "out.mp4"
    inpainter = GrayInpainter()

    erase_video(source, [caption()], target, inpainter, lambda _: None)

    before, after = decoded(source), decoded(target)
    quiet = list(range(FPS // 2 + 1, FPS - 1)) + list(range(FPS * 2 + 1, FPS * 5 // 2))
    assert np.abs(box_of(after[quiet]) - box_of(before[quiet])).mean() < 3
    assert inpainter.calls == FPS


def test_moving_picture_is_painted_only_where_the_letters_were(tmp_path: Path) -> None:
    source, _ = make_video(tmp_path, moving=True)
    target = tmp_path / "out.mp4"

    erase_video(source, [caption()], target, GrayInpainter(), lambda _: None)

    frame = box_of(decoded(target)[FPS + 5])
    painted = (np.abs(frame - 128) < 6).all(axis=-1)
    assert 0.05 < painted.mean() < 0.6
    assert (frame > 230).all(axis=-1).mean() < 0.01


def test_a_logo_is_wiped_as_a_whole_box(tmp_path: Path) -> None:
    source, _ = make_video(tmp_path, moving=True)
    target = tmp_path / "out.mp4"

    erase_video(source, [caption("logo")], target, GrayInpainter(), lambda _: None)

    frame = box_of(decoded(target)[FPS // 2 + 2])
    assert np.abs(frame[4:-4, 4:-4] - 128).mean() < 6


@pytest.mark.parametrize("mode", ["quality", "best"])
def test_cleanup_page_erases_letters_but_the_editor_keeps_whole_boxes(
    tmp_path: Path, mode: str
) -> None:
    source, _ = make_video(tmp_path, moving=True)
    store = JobStore()
    runner = JobRunner(store, FakeTranscriber([]), tmp_path, inpainter=GrayInpainter())
    job = store.create(
        "auto",
        kind="cleanup",
        regions=[caption()],
        clean_mode=mode,  # type: ignore[arg-type]
    )

    runner.run(job.id, source, None, None)

    done = store.get(job.id)
    assert done is not None and done.status == "done", done
    frame = box_of(decoded(runner.output_path(done))[FPS + 5])
    assert (np.abs(frame - 128) < 6).all(axis=-1).mean() < 0.6
