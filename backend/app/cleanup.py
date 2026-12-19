import shutil
import subprocess
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, Protocol

import numpy as np
from PIL import Image
from scipy import ndimage

from app.schemas import Area, Region

if TYPE_CHECKING:
    from rapidocr import RapidOCR

SCAN_FPS = 2
BEST_SCAN_FPS = 4
BEST_MARGIN_SECONDS = 0.5
OCR_WIDTH = 960
LOGO_WIDTH = 160
MAX_LOGO_FRAMES = 300
MAX_MISSED_FRAMES = 1
MIN_FRAMES = 2
MIN_CONFIDENCE = 0.4
MIN_OVERLAP = 0.3
PADDING = 0.01
LOGO_PADDING = 0.025
STILL_PICTURE_MOTION = 4.0
OCR_SHARE = 0.9
MAX_LOGO_STRETCH = 8
INTRO_SHARE = 0.1
MAX_BRIDGE_SECONDS = 10.0
MAX_LOGO_GROWTH = 4


class CleanupError(Exception):
    pass


class Box(NamedTuple):
    x: float
    y: float
    w: float
    h: float
    text: str = ""


class TextDetector(Protocol):
    def detect(self, image: Path) -> list[Box]: ...


class VisionTextDetector:
    def detect(self, image: Path) -> list[Box]:
        try:
            import Vision
            from Foundation import NSURL
        except ImportError as exc:
            raise CleanupError("Поиск текста работает только на Mac") from exc
        request = Vision.VNRecognizeTextRequest.alloc().init()
        request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        request.setUsesLanguageCorrection_(False)
        url = NSURL.fileURLWithPath_(str(image))
        handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(url, None)
        ok, _ = handler.performRequests_error_([request], None)
        if not ok:
            return []
        boxes = []
        for observation in request.results() or []:
            candidates = observation.topCandidates_(1)
            if not candidates or candidates[0].confidence() < MIN_CONFIDENCE:
                continue
            text = str(candidates[0].string())
            rect = observation.boundingBox()
            boxes.append(
                Box(
                    rect.origin.x,
                    1 - rect.origin.y - rect.size.height,
                    rect.size.width,
                    rect.size.height,
                    text,
                )
            )
        return boxes


class RapidTextDetector:
    def __init__(self) -> None:
        self._engine: RapidOCR | None = None

    def _reader(self) -> "RapidOCR":
        if self._engine is None:
            try:
                from rapidocr import RapidOCR
            except ImportError as exc:
                raise CleanupError("RapidOCR не установлен на сервере") from exc
            self._engine = RapidOCR()
        return self._engine

    def detect(self, image: Path) -> list[Box]:
        from rapidocr.utils.output import RapidOCROutput

        result = self._reader()(str(image))
        if not isinstance(result, RapidOCROutput):
            return []
        if result.boxes is None or result.txts is None or result.scores is None:
            return []
        with Image.open(image) as picture:
            width, height = picture.size
        boxes = []
        for corners, text, score in zip(result.boxes, result.txts, result.scores, strict=True):
            if score < MIN_CONFIDENCE:
                continue
            xs, ys = corners[:, 0], corners[:, 1]
            left, top = float(xs.min()) / width, float(ys.min()) / height
            right, bottom = float(xs.max()) / width, float(ys.max()) / height
            boxes.append(Box(left, top, right - left, bottom - top, str(text)))
        return boxes


def _overlap(a: Box, b: Box) -> float:
    width = min(a.x + a.w, b.x + b.w) - max(a.x, b.x)
    height = min(a.y + a.h, b.y + b.h) - max(a.y, b.y)
    if width <= 0 or height <= 0:
        return 0.0
    shared = width * height
    return shared / min(a.w * a.h, b.w * b.h)


def _union(a: Box, b: Box) -> Box:
    left, top = min(a.x, b.x), min(a.y, b.y)
    right, bottom = max(a.x + a.w, b.x + b.w), max(a.y + a.h, b.y + b.h)
    return Box(left, top, right - left, bottom - top)


def _padded(box: Box, padding: float = PADDING) -> tuple[float, float, float, float]:
    left, top = max(0.0, box.x - padding), max(0.0, box.y - padding)
    right = min(1.0, box.x + box.w + padding)
    bottom = min(1.0, box.y + box.h + padding)
    return left, top, right - left, bottom - top


class _Track:
    def __init__(self, box: Box, frame: int) -> None:
        self.box = box
        self.moments = [(frame, box)]
        self.texts = Counter([box.text])

    @property
    def last_frame(self) -> int:
        return self.moments[-1][0]

    @property
    def last(self) -> Box:
        return self.moments[-1][1]

    def add(self, box: Box, frame: int) -> None:
        self.box = _union(self.box, box)
        self.moments.append((frame, box))
        self.texts[box.text] += 1

    def _part(self, index: int, step: float) -> Area:
        frame, box = self.moments[index]
        following = self.moments[index + 1][0] if index + 1 < len(self.moments) else frame + 1
        x, y, w, h = _padded(box)
        start = max(0.0, (frame - 1) * step)
        return Area(x=x, y=y, w=w, h=h, start=start, end=max(following, frame + 1) * step)

    def region(self, step: float) -> Region:
        x, y, w, h = _padded(self.box)
        parts = [self._part(index, step) for index in range(len(self.moments))]
        return Region(
            kind="text",
            x=x,
            y=y,
            w=w,
            h=h,
            start=parts[0].start,
            end=parts[-1].end,
            text=self.texts.most_common(1)[0][0],
            parts=parts,
        )


def track_boxes(frames: list[list[Box]], step: float) -> list[Region]:
    tracks: list[_Track] = []
    for index, boxes in enumerate(frames):
        for box in boxes:
            match = next(
                (
                    track
                    for track in tracks
                    if index - track.last_frame <= MAX_MISSED_FRAMES + 1
                    and track.last_frame < index
                    and _overlap(track.last, box) >= MIN_OVERLAP
                ),
                None,
            )
            if match is None:
                tracks.append(_Track(box, index))
                continue
            match.add(box, index)
    lasting = [track.region(step) for track in tracks if len(track.moments) >= MIN_FRAMES]
    return _join_touching(lasting)


def _box(region: Region) -> Box:
    return Box(region.x, region.y, region.w, region.h)


def _merged(other: Region, region: Region, text: str, bridge: list[Area]) -> Region:
    union = _union(_box(region), _box(other))
    return other.model_copy(
        update={
            "x": union.x,
            "y": union.y,
            "w": union.w,
            "h": union.h,
            "end": max(other.end, region.end),
            "text": text,
            "parts": other.parts + bridge + region.parts,
        }
    )


def _join(other: Region, region: Region) -> Region | None:
    overlap = _overlap(_box(region), _box(other))
    if region.start <= other.end and other.start <= region.end and overlap > 0:
        text = " ".join(part for part in (other.text, region.text) if part)
        return _merged(other, region, text, [])
    gap = region.start - other.end
    repeated = bool(region.text) and region.text == other.text and overlap >= 0.5
    if repeated and 0 <= gap <= MAX_BRIDGE_SECONDS:
        union = _union(_box(region), _box(other))
        bridge = Area(x=union.x, y=union.y, w=union.w, h=union.h, start=other.end, end=region.start)
        return _merged(other, region, region.text, [bridge])
    return None


def _join_touching(regions: list[Region]) -> list[Region]:
    joined: list[Region] = []
    for region in sorted(regions, key=lambda item: item.start):
        for index, other in enumerate(joined):
            if (combined := _join(other, region)) is not None:
                joined[index] = combined
                break
        else:
            joined.append(region)
    return joined if len(joined) == len(regions) else _join_touching(joined)


def looks_like_logo(width: int, height: int) -> bool:
    return max(width, height) <= MAX_LOGO_STRETCH * max(1, min(width, height))


def find_static_logos(frames: np.ndarray) -> list[Box]:
    edge = int(len(frames) * INTRO_SHARE)
    frames = frames[edge : len(frames) - edge]
    if len(frames) < 4:
        return []
    change = frames.std(axis=0)
    motion = float(np.median(change))
    if motion < STILL_PICTURE_MOTION:
        return []
    rows, cols = np.gradient(frames.mean(axis=0))
    sharp = np.hypot(rows, cols) > 12
    still = change < max(2.0, motion * 0.25)
    mask = ndimage.binary_dilation(sharp & still, iterations=2)
    labels, _ = ndimage.label(mask)
    height, width = change.shape
    logos = []
    for found in ndimage.find_objects(labels):
        if found is None:
            continue
        top, bottom = found[0].start, found[0].stop
        left, right = found[1].start, found[1].stop
        share = (bottom - top) * (right - left) / (height * width)
        if 0.002 <= share <= 0.15 and looks_like_logo(right - left, bottom - top):
            logos.append(
                Box(left / width, top / height, (right - left) / width, (bottom - top) / height)
            )
    return _merge(logos)


def _merge(boxes: list[Box]) -> list[Box]:
    merged: list[Box] = []
    for box in boxes:
        for index, other in enumerate(merged):
            if _overlap(box, other) > 0:
                merged[index] = _union(box, other)
                break
        else:
            merged.append(box)
    return merged if len(merged) == len(boxes) else _merge(merged)


def probe_duration(video: Path) -> float:
    result = subprocess.run(
        [
            *("ffprobe", "-v", "error", "-show_entries", "format=duration"),
            *("-of", "csv=p=0", str(video)),
        ],
        capture_output=True,
        text=True,
    )
    try:
        return float(result.stdout.strip())
    except ValueError as exc:
        raise CleanupError("Не удалось открыть видео") from exc


def extract_frames(
    video: Path, folder: Path, ffmpeg: str, fps: int, width: int = OCR_WIDTH
) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            *(ffmpeg, "-v", "error", "-y", "-i", str(video)),
            *("-vf", f"fps={fps},scale={width}:-2", "-q:v", "3"),
            str(folder / "frame-%06d.jpg"),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise CleanupError("Не удалось открыть видео")
    return sorted(folder.glob("frame-*.jpg"))


def _logo_frames(frames: list[Path]) -> np.ndarray:
    picks = np.linspace(0, len(frames) - 1, min(len(frames), MAX_LOGO_FRAMES)).astype(int)
    images = []
    for index in picks:
        with Image.open(frames[index]) as picture:
            height = round(picture.height * LOGO_WIDTH / picture.width)
            images.append(np.asarray(picture.convert("L").resize((LOGO_WIDTH, height))))
    return np.stack(images).astype(np.float32)


def _area(box: Box) -> float:
    return box.w * box.h


def _owns(logo: Box, text: Box) -> bool:
    grown = _area(_union(logo, text)) <= MAX_LOGO_GROWTH * _area(logo)
    return grown and _overlap(logo, text) >= MIN_OVERLAP


def _absorb_texts(logos: list[Region], texts: list[Region], duration: float) -> list[Region]:
    plain: list[Region] = []
    for text in texts:
        text.end = min(text.end, duration)
        text.parts = [
            part.model_copy(update={"end": min(part.end, duration)}) for part in text.parts
        ]
        owner = next(
            (i for i, logo in enumerate(logos) if _owns(_box(logo), _box(text))),
            None,
        )
        if owner is None:
            plain.append(text)
            continue
        union = _union(_box(logos[owner]), _box(text))
        logos[owner] = logos[owner].model_copy(
            update={"x": union.x, "y": union.y, "w": union.w, "h": union.h, "text": text.text}
        )
    return logos + plain


def scan_video(
    video: Path,
    folder: Path,
    detector: TextDetector,
    progress: Callable[[float], None],
    ffmpeg: str = "ffmpeg",
    fps: int = SCAN_FPS,
) -> list[Region]:
    duration = probe_duration(video)
    try:
        frames = extract_frames(video, folder, ffmpeg, fps)
        if not frames:
            raise CleanupError("В видео нет кадров")
        found = []
        for index, frame in enumerate(frames):
            found.append(detector.detect(frame))
            progress((index + 1) / len(frames) * OCR_SHARE)
        texts = track_boxes(found, 1 / fps)
        logos = []
        for box in find_static_logos(_logo_frames(frames)):
            x, y, w, h = _padded(box, LOGO_PADDING)
            logos.append(Region(kind="logo", x=x, y=y, w=w, h=h, start=0, end=duration))
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    regions = _absorb_texts(logos, texts, duration)
    progress(1.0)
    return regions


def _probe_size(video: Path) -> tuple[int, int]:
    result = subprocess.run(
        [
            *("ffprobe", "-v", "error", "-select_streams", "v:0"),
            *("-show_entries", "stream=width,height", "-of", "csv=p=0", str(video)),
        ],
        capture_output=True,
        text=True,
    )
    try:
        width, height = result.stdout.strip().split(",")[:2]
        return int(width), int(height)
    except ValueError as exc:
        raise CleanupError("Не удалось открыть видео") from exc


def _wider(area: Area, seconds: float) -> dict[str, float]:
    return {"start": max(0.0, area.start - seconds), "end": area.end + seconds}


def widened(regions: list[Region], seconds: float) -> list[Region]:
    return [
        region.model_copy(
            update={
                **_wider(region, seconds),
                "parts": [part.model_copy(update=_wider(part, seconds)) for part in region.parts],
            }
        )
        for region in regions
    ]


def areas_of(regions: list[Region]) -> list[Area]:
    return [area for region in regions for area in region.parts or [region]]


def delogo_filter(regions: list[Region], width: int, height: int) -> str:
    parts = []
    for area in areas_of(regions):
        left = max(1, round(area.x * width))
        top = max(1, round(area.y * height))
        right = min(width - 2, round((area.x + area.w) * width))
        bottom = min(height - 2, round((area.y + area.h) * height))
        if right - left < 1 or bottom - top < 1:
            continue
        parts.append(
            f"delogo=x={left}:y={top}:w={right - left}:h={bottom - top}"
            f":enable='between(t,{area.start:.3f},{area.end:.3f})'"
        )
    return ",".join(parts)


def remove_regions(
    video: Path, regions: list[Region], target: Path, ffmpeg: str = "ffmpeg"
) -> None:
    width, height = _probe_size(video)
    graph = delogo_filter(regions, width, height) or "null"
    result = subprocess.run(
        [
            *(ffmpeg, "-v", "error", "-y", "-i", str(video), "-vf", graph),
            *("-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast"),
            *("-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"),
            *("-movflags", "+faststart", str(target)),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        target.unlink(missing_ok=True)
        lines = result.stderr.strip().splitlines()
        raise CleanupError(f"Не удалось очистить видео: {lines[-1] if lines else ''}")
