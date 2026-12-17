import subprocess
import threading
from fractions import Fraction
from pathlib import Path
from typing import IO, Any, Protocol

import numpy as np
import numpy.typing as npt
from PIL import Image

from app.cleanup import CleanupError
from app.schemas import Area

Frame = npt.NDArray[np.uint8]
Mask = npt.NDArray[np.bool_]
PixelBox = tuple[int, int, int, int]

MASK_PAD = 4
MAX_SIDE = 640
MODEL_STEP = 8


class Inpainter(Protocol):
    def fill(self, image: Frame, mask: Mask) -> Frame: ...


def pixel_box(area: Area, width: int, height: int) -> PixelBox:
    return (
        max(0, round(area.x * width)),
        max(0, round(area.y * height)),
        min(width, round((area.x + area.w) * width)),
        min(height, round((area.y + area.h) * height)),
    )


def probe_video(video: Path) -> tuple[int, int, Fraction, float]:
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


def read_exactly(stream: IO[bytes], size: int) -> bytes:
    chunks = []
    while size:
        chunk = stream.read(size)
        if not chunk:
            break
        chunks.append(chunk)
        size -= len(chunk)
    return b"".join(chunks)


def pick_device() -> str:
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

                self._device = pick_device()
                self._model = torch.jit.load(  # type: ignore[no-untyped-call]
                    str(self._path), map_location="cpu"
                ).eval()
                self._model.to(self._device)
            return self._model
