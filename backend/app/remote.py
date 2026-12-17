import contextlib
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from app.jobs import JobStore, JobTable, output_path, track_path
from app.schemas import Job, Track, Voice
from app.transcription import ProgressCallback
from app.tts import Phrase, ignore_progress

SUBMIT_ERROR_MESSAGE = "Не удалось поставить задачу в очередь, попробуй еще раз"
CRASH_MESSAGE = "Обработка прервалась на сервере, попробуй еще раз"
COMMIT_ATTEMPTS = 3
FINISHED = frozenset({"done", "failed"})
WAITING = frozenset({"queued", "processing"})


class TextTable(Protocol):
    def __getitem__(self, key: str, /) -> str: ...
    def __setitem__(self, key: str, value: str, /) -> None: ...
    def get(self, key: str, /) -> str | None: ...


class Call(Protocol):
    @property
    def object_id(self) -> str: ...


Spawn = Callable[[str, str | None, str | None, str | None], Call]


class JsonTable:
    def __init__(self, raw: TextTable, before_finish: Callable[[], object] | None = None) -> None:
        self._raw = raw
        self._before_finish = before_finish

    def __getitem__(self, key: str) -> Job:
        return Job.model_validate_json(self._raw[key])

    def __setitem__(self, key: str, value: Job) -> None:
        if self._before_finish and value.status in FINISHED:
            with contextlib.suppress(RuntimeError):
                self._before_finish()
        self._raw[key] = value.model_dump_json()

    def get(self, key: str) -> Job | None:
        text = self._raw.get(key)
        return Job.model_validate_json(text) if text else None


class FileTable:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def _path(self, key: str) -> Path:
        if not key.isalnum():
            raise KeyError(key)
        return self._folder / f"{key}.json"

    def __getitem__(self, key: str) -> str:
        text = self.get(key)
        if text is None:
            raise KeyError(key)
        return text

    def __setitem__(self, key: str, value: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".partial")
        partial.write_text(value, encoding="utf-8")
        partial.replace(path)

    def get(self, key: str) -> str | None:
        try:
            return self._path(key).read_text(encoding="utf-8")
        except (KeyError, FileNotFoundError):
            return None


class WatchedTable:
    def __init__(self, inner: JobTable, calls: TextTable, crashed: Callable[[str], bool]) -> None:
        self._inner = inner
        self._calls = calls
        self._crashed = crashed

    def __getitem__(self, key: str) -> Job:
        return self._inner[key]

    def __setitem__(self, key: str, value: Job) -> None:
        self._inner[key] = value

    def get(self, key: str) -> Job | None:
        job = self._inner.get(key)
        if job is None or job.status not in WAITING:
            return job
        call_id = self._calls.get(key)
        if call_id is None or not self._crashed(call_id):
            return job
        failed = job.model_copy(update={"status": "failed", "error": CRASH_MESSAGE})
        self._inner[key] = failed
        return failed


def _name(path: Path | None) -> str | None:
    return path.name if path else None


def retry(action: Callable[[], object], attempts: int = COMMIT_ATTEMPTS) -> None:
    for left in range(attempts - 1, -1, -1):
        try:
            action()
            return
        except RuntimeError:
            if not left:
                raise


class ModalQueue:
    def __init__(
        self,
        work_dir: Path,
        store: JobStore,
        spawn: Spawn,
        commit: Callable[[], object],
        reload: Callable[[], object],
        calls: TextTable,
    ) -> None:
        self._work_dir = work_dir
        self._store = store
        self._spawn = spawn
        self._commit = commit
        self._reload = reload
        self._calls = calls

    def submit(
        self,
        job_id: str,
        media: Path | None = None,
        image: Path | None = None,
        music: Path | None = None,
    ) -> None:
        try:
            retry(self._commit)
            call = self._spawn(job_id, _name(media), _name(image), _name(music))
        except Exception:
            self._store.update(job_id, status="failed", error=SUBMIT_ERROR_MESSAGE)
            return
        self._calls[job_id] = call.object_id

    def output_path(self, job: Job) -> Path:
        return self._fresh(output_path(self._work_dir, job))

    def track_path(self, job: Job, track: Track) -> Path:
        return self._fresh(track_path(self._work_dir, job, track))

    def _fresh(self, path: Path) -> Path:
        if not path.exists():
            with contextlib.suppress(RuntimeError):
                self._reload()
        return path


class RemoteSpeaker:
    def __init__(
        self, render: Callable[[str, Voice, str], object], reload: Callable[[], object]
    ) -> None:
        self._render = render
        self._reload = reload

    def speak(self, text: str, voice: Voice, target: Path) -> None:
        self._render(text, voice, str(target))
        self._reload()

    def speak_all(
        self, phrases: list[Phrase], voice: Voice, on_progress: ProgressCallback = ignore_progress
    ) -> None:
        for done, (text, target) in enumerate(phrases, 1):
            self.speak(text, voice, target)
            on_progress(done / len(phrases))
