import logging
import threading
from pathlib import Path
from typing import NamedTuple, Protocol

from app.cleanup import CleanupError, probe_duration
from app.instagram import InstagramError
from app.jobs import JobStore
from app.schemas import InstagramAccount, InstagramPost, Job, JobKind, PublishTarget
from app.transcription import ProgressCallback

logger = logging.getLogger(__name__)

MAX_CAPTION_LENGTH = 2200
MEGABYTE = 1024 * 1024
PUBLISHABLE_KINDS: frozenset[JobKind] = frozenset({"reel", "clip", "voiceover", "cleanup", "edit"})
FAILED_MESSAGE = "Не удалось опубликовать ролик. Проверь профиль и попробуй еще раз"


class Limits(NamedTuple):
    name: str
    min_seconds: int
    max_seconds: int
    max_megabytes: int


LIMITS: dict[PublishTarget, Limits] = {
    "reels": Limits("Reels", 3, 15 * 60, 300),
    "stories": Limits("Stories", 3, 60, 100),
}


def limits_error(target: PublishTarget, seconds: float, size: int) -> str | None:
    limits = LIMITS[target]
    if not limits.min_seconds <= seconds <= limits.max_seconds:
        return (
            f"Для {limits.name} ролик должен быть от {limits.min_seconds} "
            f"до {limits.max_seconds} секунд, а этот {seconds:.0f}"
        )
    if size > limits.max_megabytes * MEGABYTE:
        return f"Для {limits.name} файл должен быть до {limits.max_megabytes} МБ"
    return None


def video_error(video: Path, target: PublishTarget) -> str | None:
    try:
        return limits_error(target, probe_duration(video), video.stat().st_size)
    except CleanupError as exc:
        return str(exc)


class Publisher(Protocol):
    def account(self) -> InstagramAccount: ...

    def posts(self) -> list[InstagramPost]: ...

    def publish(
        self, video: Path, target: PublishTarget, caption: str, on_progress: ProgressCallback
    ) -> str | None: ...


class PublishQueue:
    def __init__(self, store: JobStore, publisher: Publisher) -> None:
        self._store = store
        self._publisher = publisher
        self._busy = threading.Lock()

    @property
    def busy(self) -> bool:
        return self._busy.locked()

    def account(self) -> InstagramAccount:
        return self._publisher.account()

    def posts(self) -> list[InstagramPost]:
        return self._publisher.posts()

    def submit(self, video: Path, target: PublishTarget, caption: str) -> Job | None:
        if not self._busy.acquire(blocking=False):
            return None
        try:
            job = self._store.create("auto", kind="publish", text=caption, publish_target=target)
            threading.Thread(
                target=self._run, args=(job.id, video, target, caption), daemon=True
            ).start()
        except BaseException:
            self._busy.release()
            raise
        return job

    def _run(self, job_id: str, video: Path, target: PublishTarget, caption: str) -> None:
        def on_progress(done: float) -> None:
            self._store.update(job_id, progress=min(done, 1.0))

        try:
            self._store.update(job_id, status="processing")
            link = self._publisher.publish(video, target, caption, on_progress)
        except InstagramError as exc:
            self._finish(job_id, status="failed", error=str(exc))
        except Exception:
            logger.exception("Publishing %s failed", job_id)
            self._finish(job_id, status="failed", error=FAILED_MESSAGE)
        else:
            self._finish(job_id, status="done", progress=1.0, post_url=link)

    def _finish(self, job_id: str, **changes: object) -> None:
        self._busy.release()
        self._store.update(job_id, **changes)
