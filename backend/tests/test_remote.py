from dataclasses import dataclass
from pathlib import Path

import pytest

from app.jobs import JobStore
from app.remote import (
    CRASH_MESSAGE,
    SUBMIT_ERROR_MESSAGE,
    JsonTable,
    ModalQueue,
    RemoteSpeaker,
    WatchedTable,
)
from app.schemas import Job, Voice
from app.tts import SAMPLE_TEXT


@dataclass
class FakeCall:
    object_id: str


def ok() -> None:
    pass


def make_queue(
    tmp_path: Path,
    store: JobStore,
    calls: list[object],
    commit: object = None,
    reload: object = None,
) -> tuple[ModalQueue, dict[str, str]]:
    ids: dict[str, str] = {}

    def spawn(*args: str | None) -> FakeCall:
        calls.append(("spawn", args))
        return FakeCall(f"fc-{args[0]}")

    def default_commit() -> None:
        calls.append("commit")

    def default_reload() -> None:
        calls.append("reload")

    queue = ModalQueue(
        tmp_path,
        store,
        spawn,
        commit or default_commit,  # type: ignore[arg-type]
        reload or default_reload,  # type: ignore[arg-type]
        ids,
    )
    return queue, ids


def test_modal_queue_commits_then_spawns_file_names(tmp_path: Path) -> None:
    calls: list[object] = []
    store = JobStore()
    job = store.create("en")
    queue, ids = make_queue(tmp_path, store, calls)

    queue.submit(job.id, tmp_path / "a.mp4", music=tmp_path / "m.mp3")

    assert calls == ["commit", ("spawn", (job.id, "a.mp4", None, "m.mp3"))]
    assert ids == {job.id: f"fc-{job.id}"}


def test_modal_queue_retries_a_failed_commit(tmp_path: Path) -> None:
    calls: list[object] = []
    failures = [RuntimeError("open files")]

    def flaky_commit() -> None:
        calls.append("commit")
        if failures:
            raise failures.pop()

    store = JobStore()
    job = store.create("en")
    queue, _ = make_queue(tmp_path, store, calls, commit=flaky_commit)

    queue.submit(job.id, tmp_path / "a.mp4")

    assert calls[:2] == ["commit", "commit"]
    assert store.get(job.id).status == "queued"  # type: ignore[union-attr]


def test_modal_queue_fails_the_job_when_submit_breaks(tmp_path: Path) -> None:
    def broken_commit() -> None:
        raise RuntimeError("open files")

    store = JobStore()
    job = store.create("en")
    queue, _ = make_queue(tmp_path, store, [], commit=broken_commit)

    queue.submit(job.id, tmp_path / "a.mp4")

    failed = store.get(job.id)
    assert failed is not None
    assert (failed.status, failed.error) == ("failed", SUBMIT_ERROR_MESSAGE)


def test_modal_queue_reloads_when_output_is_missing(tmp_path: Path) -> None:
    calls: list[object] = []
    job = JobStore().create("auto", kind="download", download_mode="audio")
    queue, _ = make_queue(tmp_path, JobStore(), calls)

    assert queue.output_path(job) == tmp_path / f"{job.id}.m4a"
    assert calls == ["reload"]


def test_modal_queue_skips_reload_when_output_exists(tmp_path: Path) -> None:
    calls: list[object] = []
    job = JobStore().create("auto", kind="download")
    (tmp_path / f"{job.id}.mp4").write_bytes(b"x")
    queue, _ = make_queue(tmp_path, JobStore(), calls)

    queue.output_path(job)

    assert calls == []


def test_modal_queue_survives_a_failed_reload(tmp_path: Path) -> None:
    def broken_reload() -> None:
        raise RuntimeError("open files")

    job = JobStore().create("auto", kind="download")
    queue, _ = make_queue(tmp_path, JobStore(), [], reload=broken_reload)

    assert queue.output_path(job) == tmp_path / f"{job.id}.mp4"


def test_remote_speaker_renders_then_reloads(tmp_path: Path) -> None:
    calls: list[object] = []

    def render(text: str, voice: Voice, target: str) -> None:
        calls.append((text, voice, target))

    speaker = RemoteSpeaker(render, lambda: calls.append("reload"))
    speaker.speak(SAMPLE_TEXT, "kokoro-male", tmp_path / "s.wav")

    assert calls == [(SAMPLE_TEXT, "kokoro-male", str(tmp_path / "s.wav")), "reload"]


def test_json_table_stores_jobs_as_json() -> None:
    raw: dict[str, str] = {}
    store = JobStore(JsonTable(raw))
    job = store.create("en", kind="voiceover", voice="kokoro-male")

    assert isinstance(raw[job.id], str)
    assert store.get(job.id) == job
    assert store.get("missing") is None


@pytest.mark.parametrize("status", ["done", "failed"])
def test_json_table_commits_files_before_finishing(status: str) -> None:
    raw: dict[str, str] = {}
    seen: list[str] = []
    store = JobStore(JsonTable(raw))
    job = store.create("en")

    def commit() -> None:
        seen.append(Job.model_validate_json(raw[job.id]).status)

    store = JobStore(JsonTable(raw, before_finish=commit))
    store.update(job.id, status="processing")
    store.update(job.id, status=status)

    assert seen == ["processing"]
    assert Job.model_validate_json(raw[job.id]).status == status


def test_json_table_finishes_even_when_commit_breaks() -> None:
    def broken_commit() -> None:
        raise RuntimeError("open files")

    raw: dict[str, str] = {}
    store = JobStore(JsonTable(raw, before_finish=broken_commit))
    job = store.create("en")
    store.update(job.id, status="done")

    assert Job.model_validate_json(raw[job.id]).status == "done"


def test_watched_table_fails_a_job_whose_call_crashed() -> None:
    raw: dict[str, str] = {}
    inner = JsonTable(raw)
    job = JobStore(inner).create("en")
    store = JobStore(WatchedTable(inner, {job.id: "fc-1"}, lambda call_id: call_id == "fc-1"))

    failed = store.get(job.id)

    assert failed is not None
    assert (failed.status, failed.error) == ("failed", CRASH_MESSAGE)
    assert Job.model_validate_json(raw[job.id]).status == "failed"


def test_watched_table_leaves_running_and_finished_jobs_alone() -> None:
    inner: dict[str, Job] = {}
    checked: list[str] = []
    running = JobStore(inner).create("en")
    finished = JobStore(inner).create("en")
    JobStore(inner).update(finished.id, status="done")

    def crashed(call_id: str) -> bool:
        checked.append(call_id)
        return False

    table = WatchedTable(inner, {running.id: "fc-r", finished.id: "fc-f"}, crashed)

    assert table.get(running.id) == inner[running.id]
    assert table.get(finished.id) == inner[finished.id]
    assert checked == ["fc-r"]


def test_modal_queue_reloads_the_volume_for_missing_tracks(tmp_path: Path) -> None:
    calls: list[object] = []
    store = JobStore()
    job = store.create("auto", kind="split")
    queue, _ = make_queue(tmp_path, store, calls)

    path = queue.track_path(job, "voice")
    assert path.name == f"{job.id}.voice.m4a"
    assert calls == ["reload"]

    path.write_bytes(b"sound")
    queue.track_path(job, "voice")
    assert calls == ["reload"]
