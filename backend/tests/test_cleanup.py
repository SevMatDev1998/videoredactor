import subprocess
from itertools import pairwise
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.cleanup import (
    Box,
    RapidTextDetector,
    VisionTextDetector,
    delogo_filter,
    find_static_logos,
    looks_like_logo,
    remove_regions,
    scan_video,
    track_boxes,
    widened,
)
from app.schemas import Area, Region

WIDTH, HEIGHT, FPS = 320, 180, 10


def moving_frames(seconds: float, logo: bool) -> np.ndarray:
    count = int(seconds * FPS)
    yy, xx = np.mgrid[0:HEIGHT, 0:WIDTH]
    frames = np.empty((count, HEIGHT, WIDTH, 3), np.uint8)
    rng = np.random.default_rng(1)
    for index in range(count):
        wave = 127 + 100 * np.sin((xx + index * 7) / 13.0) * np.cos((yy - index * 5) / 17.0)
        noisy = wave + rng.normal(0, 6, wave.shape)
        frames[index] = np.clip(noisy, 0, 255).astype(np.uint8)[..., None]
    if logo:
        frames[:, 10:40, 270:310] = 255
        frames[:, 18:32, 280:300] = 0
    return frames


def encode(frames: np.ndarray, target: Path) -> Path:
    subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24"),
            *("-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-"),
            *("-f", "lavfi", "-i", "sine=d=10", "-shortest"),
            *("-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(target)),
        ],
        input=frames.tobytes(),
        check=True,
    )
    return target


def gray(frames: np.ndarray) -> np.ndarray:
    return frames.mean(axis=3).astype(np.float32)


def test_track_boxes_joins_text_seen_in_neighbour_frames() -> None:
    title = Box(0.1, 0.8, 0.5, 0.1, "Subscribe")
    frames = [[title], [title._replace(x=0.11)], [], [title], [], [], [title], [title]]
    regions = track_boxes(frames, step=0.5)
    assert [(r.start, r.end, r.text) for r in regions] == [(0.0, 4.0, "Subscribe")]
    assert regions[0].kind == "text"
    assert regions[0].x == pytest.approx(0.09)
    assert regions[0].w == pytest.approx(0.53)


def test_track_boxes_keeps_separate_places_apart() -> None:
    top = Box(0.1, 0.1, 0.3, 0.1, "top")
    bottom = Box(0.1, 0.8, 0.3, 0.1, "bottom")
    regions = track_boxes([[top, bottom], [top, bottom]], step=0.5)
    assert sorted(r.text for r in regions) == ["bottom", "top"]


def test_finds_a_logo_that_stays_while_the_picture_moves() -> None:
    [logo] = find_static_logos(gray(moving_frames(3, logo=True)))
    assert logo.x == pytest.approx(270 / WIDTH, abs=0.03)
    assert logo.y == pytest.approx(10 / HEIGHT, abs=0.05)
    assert logo.x + logo.w == pytest.approx(310 / WIDTH, abs=0.03)
    assert logo.y + logo.h == pytest.approx(40 / HEIGHT, abs=0.05)


def test_finds_a_logo_that_shows_up_after_the_start() -> None:
    frames = moving_frames(3, logo=True)
    frames[:3] = moving_frames(0.3, logo=False)
    [logo] = find_static_logos(gray(frames))
    assert logo.x == pytest.approx(270 / WIDTH, abs=0.03)
    assert logo.y == pytest.approx(10 / HEIGHT, abs=0.05)


@pytest.mark.parametrize(
    ("width", "height", "expected"),
    [(40, 30, True), (173, 48, True), (480, 43, False), (24, 702, False)],
)
def test_logo_shape_rules_out_thin_strips(width: int, height: int, expected: bool) -> None:
    assert looks_like_logo(width, height) is expected


def test_finds_no_logo_in_a_moving_picture_without_one() -> None:
    assert find_static_logos(gray(moving_frames(3, logo=False))) == []


def test_finds_no_logo_in_a_still_picture() -> None:
    still = np.repeat(gray(moving_frames(0.1, logo=True))[:1], 30, axis=0)
    assert find_static_logos(still) == []


def region(**changes: float | str) -> Region:
    base = Region(kind="logo", x=0.5, y=0.5, w=0.2, h=0.1, start=1.0, end=2.5)
    return base.model_copy(update=changes)


def test_delogo_filter_turns_regions_into_pixels_and_times() -> None:
    assert delogo_filter([region()], 1000, 500) == (
        "delogo=x=500:y=250:w=200:h=50:enable='between(t,1.000,2.500)'"
    )


def test_delogo_filter_keeps_regions_inside_the_frame() -> None:
    assert delogo_filter([region(x=0, y=0.9, w=1, h=0.2)], 1000, 500) == (
        "delogo=x=1:y=450:w=997:h=48:enable='between(t,1.000,2.500)'"
    )


def test_remove_regions_wipes_the_logo_and_keeps_the_sound(tmp_path: Path) -> None:
    source = encode(moving_frames(2, logo=True), tmp_path / "in.mp4")
    target = tmp_path / "out.mp4"
    logo = region(x=265 / WIDTH, y=6 / HEIGHT, w=50 / WIDTH, h=38 / HEIGHT, start=0, end=10)
    remove_regions(source, [logo], target)

    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "csv=p=0",
            str(target),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert probe == ["video", "audio"]
    frame = subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-i", str(target), "-frames:v", "1"),
            *("-f", "rawvideo", "-pix_fmt", "gray", "-"),
        ],
        capture_output=True,
        check=True,
    ).stdout
    pixels = np.frombuffer(frame, np.uint8).reshape(HEIGHT, WIDTH)
    assert pixels[18:32, 280:300].mean() > 60


class LogoTextDetector:
    def detect(self, image: Path) -> list[Box]:
        return [Box(250 / WIDTH, 12 / HEIGHT, 65 / WIDTH, 25 / HEIGHT, "@zoo")]


def test_scan_video_stretches_a_logo_over_its_text(tmp_path: Path) -> None:
    source = encode(moving_frames(3, logo=True), tmp_path / "in.mp4")
    [logo] = scan_video(source, tmp_path / "frames", LogoTextDetector(), lambda _: None)
    assert logo.kind == "logo"
    assert logo.text == "@zoo"
    assert logo.x == pytest.approx(250 / WIDTH - 0.01)


class SubtitleOverLogoDetector:
    def detect(self, image: Path) -> list[Box]:
        return [Box(0.05, 0.03, 0.93, 0.25, "I think the soul")]


def test_scan_video_keeps_subtitles_apart_from_a_small_logo(tmp_path: Path) -> None:
    source = encode(moving_frames(3, logo=True), tmp_path / "in.mp4")
    regions = scan_video(source, tmp_path / "frames", SubtitleOverLogoDetector(), lambda _: None)

    assert [r.kind for r in regions] == ["logo", "text"]
    logo, text = regions
    assert logo.w < 0.2
    assert logo.text == ""
    assert text.text == "I think the soul"
    assert len(text.parts) > 0


class FakeDetector:
    def __init__(self) -> None:
        self.frames = 0

    def detect(self, image: Path) -> list[Box]:
        self.frames += 1
        return [Box(0.1, 0.7, 0.4, 0.1, "Follow")] if self.frames <= 3 else []


def test_scan_video_finds_text_and_logo(tmp_path: Path) -> None:
    source = encode(moving_frames(4, logo=True), tmp_path / "in.mp4")
    seen: list[float] = []
    detector = FakeDetector()
    regions = scan_video(source, tmp_path / "frames", detector, seen.append)

    assert [r.kind for r in regions] == ["logo", "text"]
    assert regions[0].start == 0
    assert regions[0].end == pytest.approx(4, abs=0.2)
    assert (regions[1].text, regions[1].start, regions[1].end) == ("Follow", 0, 1.5)
    assert detector.frames == 8
    assert seen[-1] == 1.0
    assert not (tmp_path / "frames").exists()


def test_scan_video_reads_more_frames_when_asked(tmp_path: Path) -> None:
    source = encode(moving_frames(4, logo=False), tmp_path / "in.mp4")
    detector = FakeDetector()
    [text] = scan_video(source, tmp_path / "frames", detector, lambda _: None, fps=4)

    assert detector.frames == 16
    assert text.end == 0.75


def test_widened_adds_time_around_each_part() -> None:
    part = Area(x=0.1, y=0.1, w=0.2, h=0.2, start=0.3, end=2)
    text = Region(kind="text", x=0.1, y=0.1, w=0.2, h=0.2, start=0.3, end=2, parts=[part])
    logo = Region(kind="logo", x=0.5, y=0.1, w=0.2, h=0.2, start=0, end=4)

    wide_text, wide_logo = widened([text, logo], 0.5)

    assert (wide_text.start, wide_text.end) == (0, 2.5)
    assert [(p.start, p.end) for p in wide_text.parts] == [(0, 2.5)]
    assert (wide_logo.start, wide_logo.end) == (0, 4.5)


def test_vision_finds_printed_text(tmp_path: Path) -> None:
    pytest.importorskip("Vision")
    picture = Image.new("RGB", (960, 540), "white")
    font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 64)
    ImageDraw.Draw(picture).text((100, 380), "FOLLOW ME", fill="black", font=font)
    picture.save(tmp_path / "frame.jpg")

    [box] = VisionTextDetector().detect(tmp_path / "frame.jpg")
    assert box.text == "FOLLOW ME"
    assert box.x == pytest.approx(100 / 960, abs=0.03)
    assert box.y == pytest.approx(390 / 540, abs=0.05)


def test_rapid_finds_printed_text(tmp_path: Path) -> None:
    pytest.importorskip("rapidocr")
    picture = Image.new("RGB", (960, 540), "white")
    font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 64)
    ImageDraw.Draw(picture).text((100, 380), "FOLLOW ME", fill="black", font=font)
    picture.save(tmp_path / "frame.jpg")

    [box] = RapidTextDetector().detect(tmp_path / "frame.jpg")
    assert box.text.replace(" ", "") == "FOLLOWME"
    assert box.x == pytest.approx(100 / 960, abs=0.03)
    assert box.y == pytest.approx(390 / 540, abs=0.05)


def test_rapid_finds_nothing_on_a_blank_frame(tmp_path: Path) -> None:
    pytest.importorskip("rapidocr")
    Image.new("RGB", (960, 540), "white").save(tmp_path / "frame.jpg")
    assert RapidTextDetector().detect(tmp_path / "frame.jpg") == []


def test_track_boxes_drops_text_seen_in_a_single_frame() -> None:
    flash = Box(0.4, 0.4, 0.05, 0.05, "Ik")
    assert track_boxes([[flash], [], [], []], step=0.5) == []


def test_track_boxes_joins_pieces_of_one_line() -> None:
    left = Box(0.05, 0.86, 0.15, 0.07, "SUB")
    right = Box(0.19, 0.86, 0.3, 0.07, "SCRIBE NOW")
    [line] = track_boxes([[left, right], [left, right], [right]], step=0.5)
    assert line.text == "SUB SCRIBE NOW"
    assert line.x == pytest.approx(0.04)
    assert line.x + line.w == pytest.approx(0.5)
    assert (line.start, line.end) == (0.0, 1.5)


def test_track_boxes_keeps_each_moment_as_its_own_area() -> None:
    first = Box(0.1, 0.8, 0.2, 0.05, "you,")
    second = Box(0.1, 0.8, 0.5, 0.05, "and depression")
    [line] = track_boxes([[first], [second], [], [second]], step=0.5)
    assert [(a.start, a.end) for a in line.parts] == [(0.0, 0.5), (0.0, 1.5), (1.0, 2.0)]
    assert line.parts[0].w == pytest.approx(0.22)
    assert line.parts[1].w == pytest.approx(0.52)
    assert line.w == pytest.approx(0.52)


def test_delogo_filter_wipes_each_moment_separately() -> None:
    moments = [
        Area(x=0.1, y=0.1, w=0.1, h=0.1, start=0, end=1),
        Area(x=0.5, y=0.5, w=0.2, h=0.1, start=1, end=2),
    ]
    text = region(kind="text").model_copy(update={"parts": moments})
    assert delogo_filter([text], 1000, 500) == (
        "delogo=x=100:y=50:w=100:h=50:enable='between(t,0.000,1.000)',"
        "delogo=x=500:y=250:w=200:h=50:enable='between(t,1.000,2.000)'"
    )


def test_track_boxes_bridges_a_watermark_the_reader_missed_for_a_while() -> None:
    mark = Box(0.42, 0.79, 0.16, 0.05, "Centralfratle")
    frames = [[mark], [mark], *([[]] * 8), [mark], [mark]]
    [line] = track_boxes(frames, step=0.5)
    assert (line.start, line.end) == (0.0, 6.0)
    covered = sorted((a.start, a.end) for a in line.parts)
    assert all(b[0] <= a[1] for a, b in pairwise(covered))


def test_track_boxes_does_not_bridge_different_text() -> None:
    first = Box(0.42, 0.79, 0.16, 0.05, "hello")
    second = Box(0.42, 0.79, 0.16, 0.05, "world")
    frames = [[first], [first], *([[]] * 8), [second], [second]]
    assert len(track_boxes(frames, step=0.5)) == 2
