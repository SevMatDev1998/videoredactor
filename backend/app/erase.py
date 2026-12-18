import subprocess
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt
from scipy import ndimage

from app.cleanup import CleanupError
from app.inpaint import Frame, Inpainter, Mask, pixel_box, probe_video, read_exactly
from app.schemas import Region

SAMPLES = 24
CONTRAST = 28.0
MATCH = 60.0
COLOR_STEP = 16
COMMON_SHARE = 0.15
INSIDE_SHARE = 0.6
PRESENT_SHARE = 0.05
BUSY_SHARE = 0.6
HALO_SHARE = 0.08
SHADOW_SHARE = 0.25
SHADOW_CONTRAST = 12.0
MIN_HALO = 2
MIN_SPECK = 6
NEIGHBOR_SECONDS = 1.0
NEIGHBOR_STEP = 2
RING = 6
STILL = 5.0
CUT = 30.0
GROUP_GAP = 12
READ_SHARE = 0.15
SHRINK = 4
Box = tuple[int, int, int, int]
Color = npt.NDArray[np.float32]


@dataclass
class Stencil:
    region: Region
    color: Color | None
    typical: float
    height: int


def zone(region: Region, seconds: float, width: int, height: int) -> Mask:
    mask = np.zeros((height, width), bool)
    for area in region.parts or [region]:
        if area.start <= seconds < area.end:
            x0, y0, x1, y1 = pixel_box(area, width, height)
            mask[y0:y1, x0:x1] = True
    return mask


def _lift(frame: Frame, size: int) -> npt.NDArray[np.float32]:
    brightness = frame.astype(np.float32).mean(axis=2)
    small = brightness[::SHRINK, ::SHRINK]
    background = ndimage.median_filter(small, size=max(3, size // SHRINK | 1))
    wide = np.repeat(np.repeat(background, SHRINK, axis=0), SHRINK, axis=1)
    lifted = brightness - wide[: brightness.shape[0], : brightness.shape[1]]
    return np.asarray(lifted, np.float32)


def _window(mask: Mask, by: int) -> tuple[slice, slice] | None:
    found = ndimage.find_objects(mask.astype(np.uint8))
    return _grown(found[0], by, mask.shape) if found and found[0] else None


def text_color(samples: list[tuple[Frame, Mask]], size: int) -> Color | None:
    colors = []
    for frame, inside in samples:
        window = _window(inside, size)
        if window is None:
            continue
        lighter = (_lift(frame[window], size) > CONTRAST) & inside[window]
        colors.append(frame[window][lighter])
    found = np.concatenate(colors) if colors else np.zeros((0, 3), np.uint8)
    if len(found) == 0:
        return None
    bins = found // COLOR_STEP
    keys, counts = np.unique(bins, axis=0, return_counts=True)
    common = keys[counts >= COMMON_SHARE * len(found)]
    if len(common) == 0:
        common = keys[counts.argmax() : counts.argmax() + 1]
    top = common[common.sum(axis=1).argmax()]
    return np.asarray(found[(bins == top).all(axis=1)].mean(axis=0), np.float32)


def glyphs(frame: Frame, inside: Mask, color: Color, height: int) -> Mask:
    mask = np.zeros(inside.shape, bool)
    window = _window(inside, max(4, height // 3))
    if window is None:
        return mask
    crop = frame[window].astype(np.float32)
    same = np.abs(crop - color).max(axis=2) < MATCH
    labels, count = ndimage.label(same)
    if not count:
        return mask
    numbers = np.arange(1, count + 1)
    sizes = ndimage.sum(same, labels, numbers)
    within = ndimage.sum(inside[window], labels, numbers)
    keep = numbers[(sizes >= MIN_SPECK) & (within >= INSIDE_SHARE * sizes)]
    found = np.isin(labels, keep)
    if found.sum() > BUSY_SHARE * inside[window].sum():
        return inside
    near = ndimage.binary_dilation(found, iterations=max(MIN_HALO, round(height * SHADOW_SHARE)))
    shadow = near & (_lift(frame[window], height) < -SHADOW_CONTRAST)
    radius = max(MIN_HALO, round(height * HALO_SHARE))
    mask[window] = ndimage.binary_dilation(found | shadow, iterations=radius)
    return mask


def letters(stencil: Stencil, frame: Frame, seconds: float) -> Mask:
    height, width = frame.shape[:2]
    inside = zone(stencil.region, seconds, width, height)
    if stencil.color is None or not inside.any():
        return inside
    found = glyphs(frame, inside, stencil.color, stencil.height)
    if found.sum() < PRESENT_SHARE * stencil.typical:
        return np.zeros(inside.shape, bool)
    return found


def _grown(found: tuple[slice, slice], by: int, shape: tuple[int, ...]) -> tuple[slice, slice]:
    rows, cols = found
    return (
        slice(max(0, rows.start - by), min(shape[0], rows.stop + by)),
        slice(max(0, cols.start - by), min(shape[1], cols.stop + by)),
    )


def _frames(video: Path, ffmpeg: str, width: int, height: int) -> Iterator[Frame]:
    decoder = subprocess.Popen(
        [*(ffmpeg, "-v", "error", "-i", str(video)), *("-f", "rawvideo", "-pix_fmt", "rgb24", "-")],
        stdout=subprocess.PIPE,
    )
    assert decoder.stdout is not None
    size = width * height * 3
    try:
        while len(chunk := read_exactly(decoder.stdout, size)) == size:
            yield np.frombuffer(chunk, np.uint8).reshape(height, width, 3)
    finally:
        decoder.stdout.close()
        decoder.wait()


def _sample_times(region: Region, fps: float) -> list[int]:
    first = max(0, int(region.start * fps))
    last = max(first + 1, int(np.ceil(region.end * fps)))
    count = min(SAMPLES, last - first)
    return sorted({round(value) for value in np.linspace(first, last - 1, count)})


def _text_height(region: Region, height: int) -> int:
    heights = [area.h for area in region.parts or [region]]
    return max(4, round(float(np.median(heights)) * height))


def find_stencils(
    video: Path,
    regions: list[Region],
    ffmpeg: str = "ffmpeg",
    progress: Callable[[float], None] = lambda _: None,
) -> list[Stencil]:
    width, height, fps, duration = probe_video(video)
    total = max(1, round(duration * fps))
    texts = [region for region in regions if region.kind == "text"]
    wanted: dict[int, list[int]] = {}
    for number, region in enumerate(texts):
        for index in _sample_times(region, float(fps)):
            wanted.setdefault(index, []).append(number)
    samples: dict[int, list[tuple[Frame, Mask]]] = {number: [] for number in range(len(texts))}
    if wanted:
        for index, frame in enumerate(_frames(video, ffmpeg, width, height)):
            for number in wanted.get(index, []):
                inside = zone(texts[number], float(index / fps), width, height)
                samples[number].append((frame.copy(), inside))
            progress(min(index / total, 1.0))
    stencils = [Stencil(region, None, 0.0, 0) for region in regions if region.kind != "text"]
    for number, region in enumerate(texts):
        size = _text_height(region, height)
        color = text_color(samples[number], size)
        counts = (
            [glyphs(frame, inside, color, size).sum() for frame, inside in samples[number]]
            if color is not None
            else []
        )
        typical = float(np.median(counts)) if counts else 0.0
        stencils.append(Stencil(region, color, typical, size))
    return stencils


def frame_mask(frame: Frame, stencils: list[Stencil], seconds: float) -> Mask:
    mask = np.zeros(frame.shape[:2], bool)
    for stencil in stencils:
        if stencil.region.start <= seconds < stencil.region.end:
            mask |= letters(stencil, frame, seconds)
    return mask


@dataclass
class Shot:
    index: int
    frame: Frame
    mask: Mask
    scene: int


def borrow(current: Shot, others: list[Shot]) -> tuple[Frame, Mask]:
    result = current.frame.copy()
    left = current.mask.copy()
    labels, _ = ndimage.label(current.mask)
    same_scene = [o for o in others if o.scene == current.scene and o.index != current.index]
    near = sorted(same_scene, key=lambda other: abs(other.index - current.index))[::NEIGHBOR_STEP]
    for number, found in enumerate(ndimage.find_objects(labels), 1):
        if found is None:
            continue
        window = _grown(found, RING, current.mask.shape)
        piece = labels[window] == number
        ring = ndimage.binary_dilation(piece, iterations=RING) & ~current.mask[window]
        for other in near:
            if (other.mask[window] & piece).any():
                continue
            seen = ring & ~other.mask[window]
            if seen.sum() < ring.sum() // 2:
                continue
            change = np.abs(
                current.frame[window][seen].astype(np.float32) - other.frame[window][seen]
            ).mean()
            if change < STILL:
                result[window][piece] = other.frame[window][piece]
                left[window][piece] = False
                break
    return result, left


def paint(frame: Frame, mask: Mask, inpainter: Inpainter) -> Frame:
    result = frame.copy()
    groups, _ = ndimage.label(ndimage.binary_dilation(mask, iterations=GROUP_GAP))
    for found in ndimage.find_objects(groups):
        if found is None:
            continue
        height = found[0].stop - found[0].start
        window = _grown(found, max(16, height), mask.shape)
        hole = mask[window]
        if hole.any():
            result[window] = inpainter.fill(result[window], hole)
    return result


def _scene_key(frame: Frame) -> np.ndarray:
    return frame[::8, ::8].mean(axis=2)


def erase_video(
    video: Path,
    regions: list[Region],
    target: Path,
    inpainter: Inpainter,
    progress: Callable[[float], None],
    ffmpeg: str = "ffmpeg",
) -> None:
    width, height, fps, duration = probe_video(video)
    total = max(1, round(duration * fps))
    stencils = find_stencils(video, regions, ffmpeg, lambda done: progress(done * READ_SHARE))
    reach = max(1, round(float(fps) * NEIGHBOR_SECONDS))
    encoder = subprocess.Popen(
        [
            *(ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24"),
            *("-s", f"{width}x{height}", "-r", str(fps), "-i", "-", "-i", str(video)),
            *("-map", "0:v", "-map", "1:a?", "-c:v", "libx264", "-preset", "veryfast"),
            *("-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"),
            *("-movflags", "+faststart", str(target)),
        ],
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert encoder.stdin is not None
    window: deque[Shot] = deque()
    written = 0
    scene = 0
    previous: np.ndarray | None = None

    def write_next() -> None:
        nonlocal written
        current = next(shot for shot in window if shot.index == written)
        frame = current.frame
        if current.mask.any():
            frame, left = borrow(current, list(window))
            if left.any():
                frame = paint(frame, left, inpainter)
        assert encoder.stdin is not None
        encoder.stdin.write(np.ascontiguousarray(frame).tobytes())
        written += 1
        while window and window[0].index < written - reach:
            window.popleft()
        progress(READ_SHARE + (1 - READ_SHARE) * min(written / total, 0.99))

    try:
        for index, frame in enumerate(_frames(video, ffmpeg, width, height)):
            key = _scene_key(frame)
            if previous is not None and np.abs(key - previous).mean() > CUT:
                scene += 1
            previous = key
            mask = frame_mask(frame, stencils, float(index / fps))
            window.append(Shot(index, frame, mask, scene))
            if index - written >= reach:
                write_next()
        while written <= (window[-1].index if window else -1):
            write_next()
    finally:
        encoder.stdin.close()
        encoder.wait()
    if encoder.returncode != 0 or written == 0:
        target.unlink(missing_ok=True)
        raise CleanupError("Не удалось дорисовать видео")
    progress(1.0)
