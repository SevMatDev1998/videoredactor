import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.instagram import InstagramError
from app.jobs import JobStore
from app.publishing import limits_error
from app.schemas import Job, PublishTarget
from tests.conftest import FakePublisher, FakeTranscriber, MakeMedia
from tests.test_api import make_client, wait_for_status


class Site:
    def __init__(self, tmp_path: Path, publisher: FakePublisher | None) -> None:
        self.store = JobStore()
        self.work_dir = tmp_path / "work"
        self.client: TestClient = make_client(
            tmp_path, FakeTranscriber([]), store=self.store, publisher=publisher
        )

    def finished(self, video: Path, **changes: object) -> Job:
        job = self.store.create("auto", kind="edit")
        (self.work_dir / f"{job.id}.mp4").write_bytes(video.read_bytes())
        return self.store.update(job.id, **({"status": "done"} | changes))


@pytest.fixture
def video(make_media: MakeMedia) -> Path:
    return make_media("ready.mp4", seconds=4)


def test_publishes_a_finished_video(tmp_path: Path, video: Path) -> None:
    publisher = FakePublisher()
    site = Site(tmp_path, publisher)
    with site.client as client:
        source = site.finished(video)
        response = client.post(
            f"/api/jobs/{source.id}/publish", data={"target": "reels", "caption": " Hello "}
        )
        assert response.status_code == 202
        assert response.json()["kind"] == "publish"
        job = wait_for_status(client, response.json()["id"], {"done", "failed"})
    assert job["status"] == "done"
    assert job["post_url"] == "https://www.instagram.com/reel/abc/"
    assert publisher.calls == [(f"{source.id}.mp4", "reels", "Hello")]


def test_shows_why_publishing_failed(tmp_path: Path, video: Path) -> None:
    site = Site(tmp_path, FakePublisher(InstagramError("Instagram не принял ролик")))
    with site.client as client:
        response = client.post(
            f"/api/jobs/{site.finished(video).id}/publish", data={"target": "stories"}
        )
        job = wait_for_status(client, response.json()["id"], {"done", "failed"})
    assert (job["status"], job["error"]) == ("failed", "Instagram не принял ролик")


def test_publishes_one_video_at_a_time(tmp_path: Path, video: Path) -> None:
    gate = threading.Event()
    publisher = FakePublisher(gate=gate)
    site = Site(tmp_path, publisher)
    with site.client as client:
        url = f"/api/jobs/{site.finished(video).id}/publish"
        first = client.post(url, data={"target": "reels"})
        assert client.post(url, data={"target": "reels"}).status_code == 409
        gate.set()
        wait_for_status(client, first.json()["id"], {"done"})
        again = client.post(url, data={"target": "reels"})
        assert again.status_code == 202
        wait_for_status(client, again.json()["id"], {"done"})
    assert len(publisher.calls) == 2


def test_rejects_what_cannot_be_published(
    tmp_path: Path, video: Path, make_media: MakeMedia
) -> None:
    publisher = FakePublisher()
    site = Site(tmp_path, publisher)
    with site.client as client:

        def post(job: Job, target: str = "reels") -> int:
            return client.post(f"/api/jobs/{job.id}/publish", data={"target": target}).status_code

        assert post(site.finished(video, status="processing")) == 409
        assert post(site.finished(video, kind="transcript")) == 422
        assert post(site.finished(video, kind="publish")) == 422
        assert post(site.finished(make_media("short.mp4", seconds=1))) == 422
        assert post(site.finished(make_media("long.mp4", seconds=61)), "stories") == 422
        assert post(site.finished(video), "feed") == 422
        assert client.post("/api/jobs/nope/publish", data={"target": "reels"}).status_code == 404
    assert publisher.calls == []


def test_tells_which_account_is_connected(tmp_path: Path) -> None:
    with Site(tmp_path, FakePublisher()).client as client:
        assert client.get("/api/instagram").json()["username"] == "lume"


def test_reports_a_broken_connection(tmp_path: Path) -> None:
    with Site(tmp_path, FakePublisher(InstagramError("Токен устарел"))).client as client:
        response = client.get("/api/instagram")
        assert (response.status_code, response.json()["detail"]) == (502, "Токен устарел")


def test_without_a_token_publishing_is_off(tmp_path: Path, video: Path) -> None:
    site = Site(tmp_path, None)
    with site.client as client:
        assert client.get("/api/instagram").json() is None
        url = f"/api/jobs/{site.finished(video).id}/publish"
        assert client.post(url, data={"target": "reels"}).status_code == 503


@pytest.mark.parametrize(
    ("target", "seconds", "megabytes", "allowed"),
    [
        ("reels", 2.9, 1, False),
        ("reels", 3, 1, True),
        ("reels", 900, 300, True),
        ("reels", 901, 1, False),
        ("reels", 60, 301, False),
        ("stories", 60, 100, True),
        ("stories", 61, 1, False),
        ("stories", 30, 101, False),
    ],
)
def test_instagram_limits(
    target: PublishTarget, seconds: float, megabytes: int, allowed: bool
) -> None:
    assert (limits_error(target, seconds, megabytes * 1024 * 1024) is None) == allowed


def test_lists_published_posts(tmp_path: Path) -> None:
    with Site(tmp_path, None).client as client:
        assert client.get("/api/instagram/posts").json() == []
    with Site(tmp_path, FakePublisher()).client as client:
        [post] = client.get("/api/instagram/posts").json()
    assert post["permalink"] == "https://www.instagram.com/reel/abc/"
    broken = FakePublisher(error=InstagramError("Нет связи"))
    with Site(tmp_path, broken).client as client:
        assert client.get("/api/instagram/posts").status_code == 502
