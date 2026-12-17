from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from app.editor import skip
from app.schemas import Brand

BRAND_DIR = "brand"
BRAND_FILE = "brand.json"


class BrandStore:
    def __init__(
        self,
        work_dir: Path,
        load: Callable[[], object] = skip,
        save: Callable[[], object] = skip,
    ) -> None:
        self._dir = work_dir / BRAND_DIR
        self._file = self._dir / BRAND_FILE
        self._load = load
        self._save = save

    def owns(self, path: Path) -> bool:
        return path == self._dir

    def read(self) -> Brand | None:
        try:
            return Brand.model_validate_json(self._file.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValidationError):
            return None

    def logo_path(self, brand: Brand) -> Path | None:
        if not brand.logo_name:
            return None
        return self._dir / f"logo{Path(brand.logo_name).suffix.lower()}"

    def write(self, brand: Brand, logo: bytes | None) -> None:
        self._load()
        self._dir.mkdir(parents=True, exist_ok=True)
        kept = self.logo_path(brand)
        if kept and logo is not None:
            kept.write_bytes(logo)
        partial = self._file.with_suffix(".partial")
        partial.write_text(brand.model_dump_json(), encoding="utf-8")
        partial.replace(self._file)
        for old in list(self._dir.iterdir()):
            if old not in (kept, self._file):
                old.unlink(missing_ok=True)
        self._save()
