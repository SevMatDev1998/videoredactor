import subprocess
import threading
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path
from typing import IO, Any, Protocol

import numpy as np
import numpy.typing as npt
from PIL import Image

from app.cleanup import CleanupError, areas_of
from app.schemas import Area, Region

Frame = npt.NDArray[np.uint8]
Mask = npt.NDArray[np.bool_]
PixelBox = tuple[int, int, int, int]

MASK_PAD = 4
MAX_SIDE = 640
MODEL_STEP = 8


class Inpainter(Protocol):
    def fill(self, image: Frame, mask: Mask) -> Frame: ...


def _touching(a: PixelBox, b: PixelBox) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _pixels(area: Area, width: int, height: int) -> PixelBox:
    return (
        max(0, round(area.x * width)),
        max(0, round(area.y * height)),
        min(width, round((area.x + area.w) * width)),
        min(height, round((area.y + area.h) * height)),
    )


def pixel_groups(
    areas: list[Area], seconds: float, width: int, height: int
) -> list[list[PixelBox]]:
    groups: list[list[PixelBox]] = []
    for area in areas:
        if not area.start <= seconds < area.end:
            continue
        box = _pixels(area, width, height)
        joined = [group for group in groups if any(_touching(box, other) for other in group)]
        merged = [box, *(other for group in joined for other in group)]
        groups = [group for group in groups if group not in joined] + [merged]
    return [sorted(group) for group in groups]


def fill_frame(frame: Frame, groups: list[list[PixelBox]], inpainter: Inpainter) -> Frame:
    height, width = frame.shape[:2]
    result = frame.copy()
    for group in groups:
        left, top = min(box[0] for box in group), min(box[1] for box in group)
        right, bottom = max(box[2] for box in group), max(box[3] for box in group)
        margin = max(16, max(box[3] - box[1] for box in group))
        x0, y0 = max(0, left - margin), max(0, top - margin)
        x1, y1 = min(width, right + margin), min(height, bottom + margin)
        mask = np.zeros((y1 - y0, x1 - x0), bool)
        for box_left, box_top, box_right, box_bottom in group:
            mask[
                max(0, box_top - MASK_PAD - y0) : box_bottom + MASK_PAD - y0,
                max(0, box_left - MASK_PAD - x0) : box_right + MASK_PAD - x0,
            ] = True
        result[y0:y1, x0:x1] = inpainter.fill(result[y0:y1, x0:x1], mask)
    return result


def _probe(video: Path) -> tuple[int, int, Fraction, float]:
    result = subprocess.run(
        [
            *("ffprobe", "-v", "error", "-select_streams", "v:0"),
            *("-show_entries", "stream=width,height,r_frame_rate:format=duration"),
            *("-of", "default=noprint_wrappers=1", str(video)),
        ],
        capture_output=True,
        text=True,
    )
    fields = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    try:
        return (
            int(fields["width"]),
            int(fields["height"]),
            Fraction(fields["r_frame_rate"]),
            float(fields["duration"]),
        )
    except (KeyError, ValueError, ZeroDivisionError) as exc:
        raise CleanupError("Не удалось открыть видео") from exc


def _read_exactly(stream: IO[bytes], size: int) -> bytes:
    chunks = []
    while size:
        chunk = stream.read(size)
        if not chunk:
            break
        chunks.append(chunk)
        size -= len(chunk)
    return b"".join(chunks)


def inpaint_video(
    video: Path,
    regions: list[Region],
    target: Path,
    inpainter: Inpainter,
    progress: Callable[[float], None],
    ffmpeg: str = "ffmpeg",
) -> None:
    width, height, fps, duration = _probe(video)
    areas = areas_of(regions)
    total = max(1, round(duration * fps))
    frame_size = width * height * 3
    decoder = subprocess.Popen(
        [
            *(ffmpeg, "-v", "error", "-i", str(video)),
            *("-f", "rawvideo", "-pix_fmt", "rgb24", "-"),
        ],
        stdout=subprocess.PIPE,
    )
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
    assert decoder.stdout is not None and encoder.stdin is not None
    try:
        index = 0
        while len(chunk := _read_exactly(decoder.stdout, frame_size)) == frame_size:
            frame = np.frombuffer(chunk, np.uint8).reshape(height, width, 3)
            groups = pixel_groups(areas, float(index / fps), width, height)
            encoder.stdin.write(
                (fill_frame(frame, groups, inpainter) if groups else frame).tobytes()
            )
            index += 1
            progress(min(index / total, 0.99))
    finally:
        encoder.stdin.close()
        decoder.stdout.close()
        decoder.wait()
        encoder.wait()
    if decoder.returncode != 0 or encoder.returncode != 0 or index == 0:
        target.unlink(missing_ok=True)
        raise CleanupError("Не удалось дорисовать видео")
    progress(1.0)


def _pick_device() -> str:
    import torch

    if torch.backends.mps.is_available():
        return "mps"
    return "cuda" if torch.cuda.is_available() else "cpu"


def _model_size(length: int, scale: float) -> int:
    return max(MODEL_STEP, round(length * scale / MODEL_STEP) * MODEL_STEP)


class LamaInpainter:
    def __init__(self, model: Path) -> None:
        self._path = model
        self._model: Any = None
        self._device = "cpu"
        self._lock = threading.Lock()

    def fill(self, image: Frame, mask: Mask) -> Frame:
        import torch

        model = self._load()
        height, width = mask.shape
        scale = min(1.0, MAX_SIDE / max(height, width))
        size = (_model_size(width, scale), _model_size(height, scale))
        small = np.array(Image.fromarray(image).resize(size, Image.Resampling.BILINEAR))
        hole = np.array(Image.fromarray(mask.astype(np.uint8) * 255).resize(size)) > 0
        picture = torch.from_numpy(small).permute(2, 0, 1)[None].float().div(255)
        holes = torch.from_numpy(hole)[None, None].float()
        with torch.inference_mode():
            painted = model(picture.to(self._device), holes.to(self._device))[0]
        result = painted.clamp(0, 1).mul(255).byte().permute(1, 2, 0).cpu().numpy()
        restored = np.asarray(
            Image.fromarray(result).resize((width, height), Image.Resampling.BILINEAR)
        )
        return np.where(mask[..., None], restored, image).astype(np.uint8)

    def _load(self) -> Any:
        with self._lock:
            if self._model is None:
                if not self._path.is_file():
                    raise CleanupError(f"Модель LaMa не найдена: {self._path}")
                import torch

                self._device = _pick_device()
                self._model = torch.jit.load(  # type: ignore[no-untyped-call]
                    str(self._path), map_location="cpu"
                ).eval()
                self._model.to(self._device)
            return self._model
