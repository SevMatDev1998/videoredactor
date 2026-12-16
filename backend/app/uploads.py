import shutil
import uuid
from collections.abc import Callable
from pathlib import Path

from fastapi import UploadFile

ALLOWED_EXTENSIONS = frozenset({".mp4", ".mov", ".mkv", ".webm", ".avi", ".mp3", ".wav", ".m4a"})
VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".mkv", ".webm", ".avi"})
IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp"})
MUSIC_EXTENSIONS = frozenset({".mp3", ".m4a", ".wav", ".aac", ".ogg", ".flac"})
CHUNK_SIZE = 1024 * 1024
MAX_AGE_SECONDS = 3 * 24 * 3600


def too_large_detail(max_mb: int) -> str:
    return f"Файл больше {max_mb} МБ"


def keep_nothing(_: Path) -> bool:
    return False


def clear_dir(path: Path, keep: Callable[[Path], bool] = keep_nothing) -> None:
    path.mkdir(parents=True, exist_ok=True)
    for child in [child for child in path.iterdir() if not keep(child)]:
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()


def remove_older_than(
    path: Path, max_age_seconds: float, now: float, keep: Callable[[Path], bool] = keep_nothing
) -> int:
    old = [
        child
        for child in path.iterdir()
        if child.stat().st_mtime < now - max_age_seconds and not keep(child)
    ]
    for child in old:
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    return len(old)


class UnsupportedFileType(Exception):
    pass


class FileTooLarge(Exception):
    pass


async def save_upload(
    file: UploadFile, dest_dir: Path, max_bytes: int, allowed: frozenset[str] = ALLOWED_EXTENSIONS
) -> Path:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in allowed:
        raise UnsupportedFileType(suffix)
    target = dest_dir / f"{uuid.uuid4().hex}{suffix}"
    written = 0
    try:
        with target.open("wb") as out:
            while chunk := await file.read(CHUNK_SIZE):
                written += len(chunk)
                if written > max_bytes:
                    raise FileTooLarge(max_bytes)
                out.write(chunk)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target
