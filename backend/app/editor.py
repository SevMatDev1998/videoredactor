import hashlib
import json
import shutil
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ValidationError

from app.schemas import Job, Segment
from app.transcription import Transcript

STATE_FILE = "editor.json"
DRAFTS_DIR = "editor-drafts"


class Speech(BaseModel):
    transcript: Transcript
    segments: list[Segment]


class EditorState(BaseModel):
    source: str
    edits: list[str]
    kept: list[str] = []


def skip() -> None:
    return None


class EditorProject:
    def __init__(
        self,
        work_dir: Path,
        load: Callable[[], object] = skip,
        save: Callable[[], object] = skip,
    ) -> None:
        self._load = load
        self._save = save
        self._work_dir = work_dir
        self._file = work_dir / STATE_FILE

    def read(self) -> EditorState | None:
        try:
            return EditorState.model_validate_json(self._file.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValidationError):
            return None

    def add(self, source: str, edit: str, *kept: str) -> None:
        state = self.read()
        same = state is not None and state.source == source
        edits = state.edits if state and same else []
        known = state.kept if state and same else []
        fresh = EditorState(
            source=source, edits=[*edits, edit], kept=[*known, *(k for k in kept if k not in known)]
        )
        partial = self._file.with_suffix(".partial")
        partial.write_text(fresh.model_dump_json(), encoding="utf-8")
        partial.replace(self._file)

    def owns(self, path: Path) -> bool:
        state = self.read()
        if state is None:
            return False
        ids = {state.source, *state.edits, *state.kept}
        return path.name in (STATE_FILE, DRAFTS_DIR) or path.name.split(".")[0] in ids

    def erase(self) -> None:
        self._load()
        owned = [path for path in self._work_dir.iterdir() if self.owns(path)]
        for path in owned:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        self._save()


class Drafts:
    def __init__(self, work_dir: Path, job: Job) -> None:
        self._keep = job.source_job is not None
        self._source = job.source_job or job.id
        self._dir = work_dir / (DRAFTS_DIR if self._keep else f"{job.id}-drafts")
        self._dir.mkdir(parents=True, exist_ok=True)

    def path(self, suffix: str, *parts: str | float | None) -> Path:
        key = json.dumps([self._source, *parts])
        return self._dir / f"{hashlib.sha256(key.encode()).hexdigest()}{suffix}"

    def close(self) -> None:
        if not self._keep:
            shutil.rmtree(self._dir, ignore_errors=True)
