import contextlib
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from app.jobs import JobStore, JobTable, output_path
from app.schemas import Job, Voice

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


def _attempt(action: Callable[[], object], attempts: int) -> None:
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
            _attempt(self._commit, COMMIT_ATTEMPTS)
            call = self._spawn(job_id, _name(media), _name(image), _name(music))
        except Exception:
            self._store.update(job_id, status="failed", error=SUBMIT_ERROR_MESSAGE)
            return
        self._calls[job_id] = call.object_id

    def output_path(self, job: Job) -> Path:
        path = output_path(self._work_dir, job)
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
