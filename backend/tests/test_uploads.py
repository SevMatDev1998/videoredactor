from pathlib import Path

import pytest

from app.uploads import FileTooLarge, UnsupportedFileType, save_upload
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
