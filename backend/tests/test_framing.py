import subprocess
from pathlib import Path

import numpy as np
import pytest
from scipy import ndimage

from app.cleanup import Box
from app.framing import (
    FACE_FPS,
    Shot,
    Window,
    camera_path,
    content_box,
    crop_commands,
    crop_window,
    face_center,
    look,
    manual_window,
    picture,
    under_bar,
)
from app.reels import FPS
from app.schemas import Rect

WHOLE = Rect(x=0, y=0, w=1, h=1)


def blurred_sides_frame(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    frame = ndimage.gaussian_filter(rng.uniform(0, 255, (270, 480)), 25)
    frame[:, 164:316] = rng.uniform(0, 255, (270, 152))
    frame[220:260, 10:60] = rng.uniform(0, 255, (40, 50))
    return frame.astype(np.float32)


def test_content_box_finds_the_sharp_video_between_blurred_sides() -> None:
    box = content_box([blurred_sides_frame(seed) for seed in range(4)])

    assert box.x == pytest.approx(164 / 480, abs=0.02)
    assert box.w == pytest.approx(152 / 480, abs=0.03)
    assert (box.y, box.h) == pytest.approx((0, 1), abs=0.02)


def test_content_box_keeps_a_frame_that_is_sharp_everywhere() -> None:
    rng = np.random.default_rng(1)
    frames = [rng.uniform(0, 255, (270, 480)).astype(np.float32) for _ in range(3)]

    assert content_box(frames) == WHOLE


def test_content_box_keeps_a_frame_with_nothing_sharp() -> None:
    assert content_box([np.full((270, 480), 40, np.float32)]) == WHOLE


def test_crop_window_takes_the_full_height_of_a_wide_video() -> None:
    assert crop_window(1920, 1080, WHOLE, 1.0, (0.5, 0.5)) == Window(608, 1080, 656, 0)


def test_crop_window_zooms_into_the_center() -> None:
    assert crop_window(1920, 1080, WHOLE, 2.0, (0.5, 0.5)) == Window(304, 540, 808, 270)


def test_crop_window_stays_inside_the_frame() -> None:
    assert crop_window(1920, 1080, WHOLE, 1.0, (0.0, 0.5)) == Window(608, 1080, 0, 0)
    assert crop_window(1920, 1080, WHOLE, 1.0, (1.0, 0.5)).x == 1920 - 608


def test_crop_window_stays_inside_a_narrow_video_in_a_wide_frame() -> None:
    content = Rect(x=660 / 1920, y=0, w=600 / 1920, h=1)

    window = crop_window(1920, 1080, content, 1.0, (0.1, 0.5))

    assert window == Window(600, 1066, 660, 7)


def test_manual_window_keeps_the_chosen_place_in_nine_by_sixteen() -> None:
    box = Rect(x=0.25, y=0, w=607.5 / 1920, h=1)

    assert manual_window(1920, 1080, box) == Window(608, 1080, 480, 0)


def test_manual_window_never_leaves_the_frame() -> None:
    window = manual_window(1920, 1080, Rect(x=0.9, y=0.2, w=0.3, h=1))

    assert window.x + window.w <= 1920
    assert window.y + window.h <= 1080


def test_face_center_follows_the_biggest_face() -> None:
    faces = [Box(0.1, 0.2, 0.05, 0.1), Box(0.6, 0.3, 0.2, 0.3)]

    assert face_center(faces) == pytest.approx((0.7, 0.45))
    assert face_center([]) is None


def test_camera_stands_still_while_the_face_only_shakes() -> None:
    shaky = [(0.5 + 0.01 * (-1) ** i, 0.5) for i in range(25)]

    path = camera_path(shaky, (0.3, 1.0), (0.5, 0.5), frames=150)

    xs = [x for x, _ in path]
    assert max(xs) - min(xs) < 0.005


def test_camera_glides_to_a_face_that_moved() -> None:
    moved: list[tuple[float, float] | None] = [(0.3, 0.5)] * 15 + [(0.7, 0.5)] * 25

    path = camera_path(moved, (0.3, 1.0), (0.5, 0.5), frames=240)

    xs = np.array([x for x, _ in path])
    assert np.abs(np.diff(xs)).max() < 0.02
    assert np.all(np.diff(xs) >= -1e-9)
    assert xs[-1] == pytest.approx(0.7, abs=0.05)


def test_camera_ignores_a_single_wrong_face() -> None:
    blink = [(0.5, 0.5)] * 10 + [(0.9, 0.5)] + [(0.5, 0.5)] * 10

    path = camera_path(blink, (0.3, 1.0), (0.5, 0.5), frames=126)

    assert max(x for x, _ in path) < 0.52


def test_camera_waits_in_the_middle_without_faces() -> None:
    path = camera_path([None, None, None], (0.3, 1.0), (0.4, 0.5), frames=18)

    assert path == [(0.4, 0.5)] * 18


def test_camera_holds_the_last_face_through_a_gap() -> None:
    gap = [(0.3, 0.5)] * 10 + [None] * 10

    path = camera_path(gap, (0.3, 1.0), (0.5, 0.5), frames=120)

    assert path[-1][0] == pytest.approx(0.3, abs=0.01)


def test_crop_commands_move_the_crop_only_when_it_changes() -> None:
    windows = [Window(608, 1080, 100, 0)] * 2 + [Window(608, 1080, 102, 0)]

    assert crop_commands(windows) == (
        "0.000 crop@camera x 100, crop@camera y 0;\n0.067 crop@camera x 102, crop@camera y 0;\n"
    )


def wide_media(tmp_path: Path, seconds: int = 1) -> Path:
    path = tmp_path / "wide.mp4"
    subprocess.run(
        [
            *("ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi"),
            *("-i", f"testsrc=size=320x180:rate={FPS}:duration={seconds}"),
            *("-c:v", "mpeg4", str(path)),
        ],
        check=True,
    )
    return path


def frame_size(video: Path) -> tuple[int, int]:
    result = subprocess.run(
        [
            *("ffprobe", "-v", "error", "-select_streams", "v:0"),
            *("-show_entries", "stream=width,height", "-of", "csv=p=0", str(video)),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    width, height = result.stdout.strip().split(",")
    return int(width), int(height)


def render_picture(video: Path, graph: str, target: Path) -> None:
    subprocess.run(
        [
            *("ffmpeg", "-loglevel", "error", "-y", "-i", str(video)),
            *("-filter_complex", f"{graph}[v]", "-map", "[v]", str(target)),
        ],
        check=True,
        cwd=target.parent,
    )


class OneFace:
    def __init__(self) -> None:
        self.frames = 0

    def detect(self, image: Path) -> list[Box]:
        self.frames += 1
        return [Box(0.6, 0.2, 0.1, 0.2)]


def test_look_measures_the_frame_and_finds_faces(tmp_path: Path) -> None:
    detector = OneFace()

    shot = look(wide_media(tmp_path), tmp_path / "frames", "ffmpeg", detector)

    assert (shot.width, shot.height) == (320, 180)
    assert detector.frames == FACE_FPS
    assert shot.faces[0] == pytest.approx((0.65, 0.3))
    assert not (tmp_path / "frames").exists()


def test_look_without_a_detector_finds_no_faces(tmp_path: Path) -> None:
    shot = look(wide_media(tmp_path), tmp_path / "frames", "ffmpeg", None)

    assert shot.faces == []


@pytest.mark.parametrize(
    ("frame", "zoom", "crop"),
    [
        ("fit", 1.0, None),
        ("fit", 1.5, None),
        ("fill", 1.2, None),
        ("face", 1.0, None),
        ("manual", 1.0, Rect(x=0.1, y=0, w=0.3164, h=1)),
    ],
)
def test_every_frame_makes_a_vertical_picture(
    tmp_path: Path, frame: str, zoom: float, crop: Rect | None
) -> None:
    video = wide_media(tmp_path)
    shot = Shot(width=320, height=180, content=WHOLE, faces=[(0.2, 0.5)] * 3 + [(0.8, 0.5)] * 3)
    target = tmp_path / "out.mp4"

    graph = picture(shot, frame, zoom, crop, tmp_path / "moves.txt")  # type: ignore[arg-type]
    render_picture(video, graph, target)

    assert frame_size(target) == (1080, 1920)


def test_face_picture_moves_the_crop(tmp_path: Path) -> None:
    shot = Shot(width=320, height=180, content=WHOLE, faces=[(0.2, 0.5)] * 3 + [(0.8, 0.5)] * 3)
    moves = tmp_path / "moves.txt"

    graph = picture(shot, "face", 1.0, None, moves)

    assert f"sendcmd=f={moves.name}" in graph
    assert len(set(moves.read_text().splitlines())) > 1


def test_crop_window_fits_the_area_under_a_title_bar() -> None:
    assert crop_window(1920, 1080, WHOLE, 1.0, (0.5, 0.5), 1632) == Window(714, 1080, 603, 0)


def test_manual_window_takes_the_shape_of_the_area() -> None:
    window = manual_window(1920, 1080, Rect(x=0.3, y=0, w=0.3, h=1), 1632)

    assert window.w / window.h == pytest.approx(1080 / 1632, abs=0.01)


@pytest.mark.parametrize(
    ("frame", "zoom", "crop"),
    [
        ("fit", 1.0, None),
        ("fit", 1.5, None),
        ("fill", 1.0, None),
        ("face", 1.2, None),
        ("manual", 1.0, Rect(x=0.1, y=0, w=0.4, h=1)),
    ],
)
def test_every_frame_fills_the_area_under_a_title_bar(
    tmp_path: Path, frame: str, zoom: float, crop: Rect | None
) -> None:
    video = wide_media(tmp_path)
    shot = Shot(width=320, height=180, content=WHOLE, faces=[(0.2, 0.5)] * 3 + [(0.8, 0.5)] * 3)
    target = tmp_path / "out.mp4"

    graph = picture(shot, frame, zoom, crop, tmp_path / "moves.txt", 1632)  # type: ignore[arg-type]
    render_picture(video, graph, target)

    assert frame_size(target) == (1080, 1632)


def top_pixel(video: Path, y: int) -> tuple[int, ...]:
    raw = subprocess.run(
        [
            *("ffmpeg", "-loglevel", "error", "-i", str(video), "-frames:v", "1"),
            *("-f", "rawvideo", "-pix_fmt", "rgb24", "-"),
        ],
        capture_output=True,
        check=True,
    ).stdout
    row = raw[y * 1080 * 3 : (y + 1) * 1080 * 3]
    return tuple(row[540 * 3 : 540 * 3 + 3])


@pytest.mark.parametrize("style", ["dark", "blur"])
def test_the_title_bar_keeps_the_picture_below_it(tmp_path: Path, style: str) -> None:
    video = wide_media(tmp_path)
    shot = Shot(width=320, height=180, content=WHOLE)
    target = tmp_path / "out.mp4"

    graph = under_bar(picture(shot, "fill", 1.0, None, tmp_path / "m.txt", 1632), 288, style)  # type: ignore[arg-type]
    render_picture(video, graph, target)

    assert frame_size(target) == (1080, 1920)
    band = top_pixel(target, 100)
    if style == "dark":
        assert max(band) < 40
    else:
        assert max(band) > 0


def frame_at(video: Path, seconds: float) -> bytes:
    return subprocess.run(
        [
            *("ffmpeg", "-loglevel", "error", "-ss", str(seconds), "-i", str(video)),
            *(
                "-frames:v",
                "1",
                "-vf",
                "crop=1080:1632:0:288",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "gray",
                "-",
            ),
        ],
        capture_output=True,
        check=True,
    ).stdout


def test_a_blurred_bar_moves_the_camera_like_a_dark_one(tmp_path: Path) -> None:
    video = wide_media(tmp_path, seconds=3)
    shot = Shot(width=320, height=180, content=WHOLE, faces=[(0.2, 0.5)] * 5 + [(0.85, 0.5)] * 10)
    outputs = []
    for style in ("dark", "blur"):
        target = tmp_path / f"{style}.mp4"
        moves = tmp_path / f"{style}.txt"
        render_picture(
            video, under_bar(picture(shot, "face", 1.0, None, moves, 1632), 288, style), target
        )  # type: ignore[arg-type]
        outputs.append(target)

    dark, blur = (np.frombuffer(frame_at(path, 2.5), np.uint8).astype(int) for path in outputs)
    assert np.abs(dark - blur).mean() < 3
