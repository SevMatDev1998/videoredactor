import math
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import numpy as np
import numpy.typing as npt
from PIL import Image
from pydantic import BaseModel
from scipy import ndimage

from app.cleanup import Box, CleanupError, TextDetector, extract_frames
from app.inpaint import probe_video
from app.reels import BACKGROUND_FILTER, FPS, HEIGHT, WIDTH
from app.schemas import BarStyle, Frame, Rect

if TYPE_CHECKING:
    import cv2

FaceDetector = TextDetector
Point = tuple[float, float]
Gray = npt.NDArray[np.float32]

ANALYSIS_WIDTH = 640
CONTENT_FPS = 1
CONTENT_FRAMES = 12
FACE_FPS = 5
SHARP_LEVEL = 8.0
SHARP_SHARE = 0.1
FLAT_SHARE = 0.05
SMOOTH_SHARE = 0.02
GAP_SHARE = 0.02
MIN_CONTENT = 0.25
FULL_CONTENT = 0.95
CONTENT_INSET = 0.02
MEDIAN_SAMPLES = 5
DEADZONE = 0.15
SMOOTH_SECONDS = 0.5
FACE_DROP = 0.12
WHOLE = Rect(x=0, y=0, w=1, h=1)
BAR_COLOR = "0x111114"
CAMERA = "crop@camera"
NO_FACE_MODEL_MESSAGE = "Поиск лиц не настроен на сервере"


class Window(NamedTuple):
    w: int
    h: int
    x: int
    y: int


class Shot(BaseModel):
    width: int
    height: int
    content: Rect
    faces: list[Point | None] = []


def _sharpness(frame: Gray) -> npt.NDArray[np.bool_]:
    across = np.abs(np.diff(frame, axis=1))[:-1]
    down = np.abs(np.diff(frame, axis=0))[:, :-1]
    return np.asarray(np.maximum(across, down) > SHARP_LEVEL)


def _span(scores: npt.NDArray[np.float64]) -> tuple[float, float]:
    size = len(scores)
    smooth = ndimage.uniform_filter1d(scores, max(1, round(size * SMOOTH_SHARE)))
    sharp = ndimage.binary_closing(
        smooth >= SHARP_SHARE, structure=np.ones(max(1, round(size * GAP_SHARE)))
    )
    labels, count = ndimage.label(sharp)
    if not count:
        return 0.0, 1.0
    sizes = np.bincount(labels.ravel())[1:]
    run = np.flatnonzero(labels == int(np.argmax(sizes)) + 1)
    inside = run[scores[run] >= SHARP_SHARE]
    if not len(inside):
        return 0.0, 1.0
    start, end = int(inside[0]), int(inside[-1]) + 1
    share = (end - start) / size
    outside = np.concatenate([scores[:start], scores[end:]])
    if share >= FULL_CONTENT or share < MIN_CONTENT or np.median(outside) >= FLAT_SHARE:
        return 0.0, 1.0
    inset = (end - start) * CONTENT_INSET
    return (start + inset) / size, (end - inset) / size


def content_box(frames: list[Gray]) -> Rect:
    sharp = [_sharpness(frame) for frame in frames]
    columns = np.median([mask.mean(axis=0) for mask in sharp], axis=0)
    left, right = _span(columns)
    width = sharp[0].shape[1]
    first, last = round(left * width), round(right * width)
    rows = np.median([mask[:, first:last].mean(axis=1) for mask in sharp], axis=0)
    top, bottom = _span(rows)
    return Rect(x=left, y=top, w=right - left, h=bottom - top)


def _even(value: float) -> int:
    return max(2, round(value / 2) * 2)


def _place(size: int, length: int, low: float, high: float, center: float) -> int:
    start = min(max(center - length / 2, low), high - length)
    return round(min(max(start, 0), size - length))


def _placed(width: int, height: int, w: int, h: int, center: Point, bounds: Rect) -> Window:
    x = _place(width, w, bounds.x * width, (bounds.x + bounds.w) * width, center[0] * width)
    y = _place(height, h, bounds.y * height, (bounds.y + bounds.h) * height, center[1] * height)
    return Window(w, h, x, y)


def crop_window(
    width: int, height: int, content: Rect, zoom: float, center: Point, area: int = HEIGHT
) -> Window:
    aspect = WIDTH / area
    room_w, room_h = content.w * width, content.h * height
    if room_w / room_h > aspect:
        w, h = room_h * aspect, room_h
    else:
        w, h = room_w, room_w / aspect
    w, h = min(_even(w / zoom), width), min(_even(h / zoom), height)
    return _placed(width, height, w, h, center, content)


def manual_window(width: int, height: int, box: Rect, area: int = HEIGHT) -> Window:
    aspect = WIDTH / area
    w, h = box.w * width, box.w * width / aspect
    if h > height:
        w, h = height * aspect, height
    w, h = min(_even(w), width), min(_even(h), height)
    center = (box.x + box.w / 2, box.y + box.h / 2)
    return _placed(width, height, w, h, center, WHOLE)


def face_center(faces: list[Box]) -> Point | None:
    if not faces:
        return None
    face = max(faces, key=lambda box: box.w * box.h)
    return face.x + face.w / 2, face.y + face.h / 2


def _filled(centers: list[Point | None]) -> list[Point]:
    known = [center for center in centers if center]
    last = known[0]
    filled = []
    for center in centers:
        last = center or last
        filled.append(last)
    return filled


def camera_path(
    centers: list[Point | None],
    window: Point,
    fallback: Point,
    frames: int,
    sample_fps: int = FACE_FPS,
    fps: int = FPS,
) -> list[Point]:
    if not any(centers):
        return [fallback] * frames
    samples = ndimage.median_filter(
        np.array(_filled(centers)), size=(MEDIAN_SAMPLES, 1), mode="nearest"
    )
    dead = np.array(window) * DEADZONE
    hold = samples[0].copy()
    held = []
    for sample in samples:
        shift = sample - hold
        hold = hold + np.sign(shift) * np.maximum(np.abs(shift) - dead, 0)
        held.append(hold)
    smooth = ndimage.gaussian_filter1d(
        np.array(held), SMOOTH_SECONDS * sample_fps, axis=0, mode="nearest"
    )
    times = np.arange(len(smooth)) / sample_fps
    moments = np.arange(frames) / fps
    xs = np.interp(moments, times, smooth[:, 0])
    ys = np.interp(moments, times, smooth[:, 1])
    return [(float(x), float(y)) for x, y in zip(xs, ys, strict=True)]


def crop_commands(windows: list[Window], fps: int = FPS) -> str:
    lines = []
    last: tuple[int, int] | None = None
    for index, window in enumerate(windows):
        if (window.x, window.y) != last:
            lines.append(f"{index / fps:.3f} {CAMERA} x {window.x}, {CAMERA} y {window.y};\n")
            last = window.x, window.y
    return "".join(lines)


def fit_picture(zoom: float, area: int = HEIGHT) -> str:
    if zoom <= 1 and area == HEIGHT:
        return BACKGROUND_FILTER
    return (
        f"[0:v]scale={WIDTH}:{area}:force_original_aspect_ratio=increase,"
        f"crop={WIDTH}:{area},gblur=sigma=40,eq=brightness=-0.25[bg];"
        f"[0:v]scale={round(WIDTH * zoom)}:{round(area * zoom)}"
        ":force_original_aspect_ratio=decrease,"
        f"crop='min(iw,{WIDTH})':'min(ih,{area})'[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2"
    )


def crop_picture(window: Window, moves: str = "", area: int = HEIGHT) -> str:
    return (
        f"[0:v]{moves}{CAMERA}={window.w}:{window.h}:{window.x}:{window.y},"
        f"scale={WIDTH}:{area}:flags=lanczos,setsar=1"
    )


def under_bar(picture: str, band: int, style: BarStyle) -> str:
    if band <= 0:
        return picture
    if style == "dark":
        return f"{picture},pad={WIDTH}:{HEIGHT}:0:{band}:color={BAR_COLOR}"
    return (
        f"[0:v]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
        f"crop={WIDTH}:{HEIGHT},gblur=sigma=40,eq=brightness=-0.25[barbg];"
        f"{picture}[area];[barbg][area]overlay=0:{band}"
    )


def _middle(box: Rect) -> Point:
    return box.x + box.w / 2, box.y + box.h / 2


def picture(
    shot: Shot, frame: Frame, zoom: float, crop: Rect | None, moves: Path, area: int = HEIGHT
) -> str:
    if frame == "fit":
        return fit_picture(zoom, area)
    if frame == "manual" and crop:
        return crop_picture(manual_window(shot.width, shot.height, crop, area), area=area)
    middle = _middle(shot.content)
    still = crop_window(shot.width, shot.height, shot.content, zoom, middle, area)
    if frame != "face" or not shot.faces:
        return crop_picture(still, area=area)
    room = (still.w / shot.width, still.h / shot.height)
    lifted = [(face[0], face[1] + FACE_DROP * room[1]) if face else None for face in shot.faces]
    frames = math.ceil(len(shot.faces) * FPS / FACE_FPS) + FPS
    path = camera_path(lifted, room, middle, frames)
    windows = [crop_window(shot.width, shot.height, shot.content, zoom, at, area) for at in path]
    moves.write_text(crop_commands(windows), encoding="utf-8")
    return crop_picture(windows[0], f"sendcmd=f={moves.name},", area)


def _gray(frame: Path) -> Gray:
    with Image.open(frame) as image:
        return np.asarray(image.convert("L"), dtype=np.float32)


def look(video: Path, folder: Path, ffmpeg: str, detector: FaceDetector | None) -> Shot:
    width, height, _, _ = probe_video(video)
    fps = FACE_FPS if detector else CONTENT_FPS
    try:
        frames = extract_frames(video, folder, ffmpeg, fps, ANALYSIS_WIDTH)
        picks = np.linspace(0, len(frames) - 1, min(len(frames), CONTENT_FRAMES)).astype(int)
        content = content_box([_gray(frames[index]) for index in picks]) if frames else WHOLE
        faces = [face_center(detector.detect(frame)) for frame in frames] if detector else []
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return Shot(width=width, height=height, content=content, faces=faces)


class YunetFaceDetector:
    def __init__(self, model: Path) -> None:
        self._model = model
        self._net: cv2.FaceDetectorYN | None = None

    def detect(self, image: Path) -> list[Box]:
        import cv2

        picture = cv2.imread(str(image))
        if picture is None:
            return []
        height, width = picture.shape[:2]
        if self._net is None:
            if not self._model.is_file():
                raise CleanupError(NO_FACE_MODEL_MESSAGE)
            self._net = cv2.FaceDetectorYN.create(str(self._model), "", (width, height))
        self._net.setInputSize((width, height))
        _, faces = self._net.detect(picture)
        if faces is None:
            return []
        return [
            Box(float(x) / width, float(y) / height, float(w) / width, float(h) / height)
            for x, y, w, h in faces[:, :4]
        ]
