import os
import time
from pathlib import Path

import pytest

from app.uploads import (
    MAX_AGE_SECONDS,
    FileTooLarge,
    UnsupportedFileType,
    remove_older_than,
    save_upload,
)
from tests.conftest import upload


async def test_save_upload_accepts_uppercase_extension(tmp_path: Path) -> None:
    path = await save_upload(upload("IMG_1769.MOV", b"x" * 10), tmp_path, 100)
    assert path.suffix == ".mov"
    assert path.parent == tmp_path
    assert path.read_bytes() == b"x" * 10


async def test_save_upload_rejects_unknown_extension(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedFileType):
        await save_upload(upload("doc.pdf", b"x"), tmp_path, 100)
    assert list(tmp_path.iterdir()) == []


async def test_save_upload_rejects_missing_filename(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedFileType):
        await save_upload(upload("", b"x"), tmp_path, 100)


async def test_save_upload_too_large_removes_partial_file(tmp_path: Path) -> None:
    with pytest.raises(FileTooLarge):
        await save_upload(upload("a.mp4", b"x" * 101), tmp_path, 100)
    assert list(tmp_path.iterdir()) == []


async def test_save_upload_accepts_exact_limit(tmp_path: Path) -> None:
    path = await save_upload(upload("a.mp4", b"x" * 100), tmp_path, 100)
    assert path.stat().st_size == 100


def test_remove_older_than_keeps_fresh_files(tmp_path: Path) -> None:
    now = time.time()
    old_file, old_folder, fresh = (
        tmp_path / "old.mp4",
        tmp_path / "old-frames",
        tmp_path / "new.mp4",
    )
    old_file.write_bytes(b"x")
    old_folder.mkdir()
    (old_folder / "1.png").write_bytes(b"x")
    fresh.write_bytes(b"x")
    four_days_ago = now - 4 * 24 * 3600
    for path in (old_file, old_folder):
        os.utime(path, (four_days_ago, four_days_ago))

    assert remove_older_than(tmp_path, MAX_AGE_SECONDS, now) == 2
    assert [p.name for p in tmp_path.iterdir()] == ["new.mp4"]
