import json
from pathlib import Path

import httpx
import pytest

from app.instagram import (
    EXPIRED_TOKEN_MESSAGE,
    NO_ACCOUNT_MESSAGE,
    PUBLISH_UNKNOWN_MESSAGE,
    TOO_SLOW_MESSAGE,
    UPLOAD_ATTEMPTS,
    UPLOAD_MESSAGE,
    InstagramClient,
    InstagramError,
)

Reply = httpx.Response | Exception
CONTENT = b"movie" * 1000


class FakeGraph:
    def __init__(self, **changes: Reply | list[Reply]) -> None:
        replies: dict[str, Reply | list[Reply]] = {
            "assigned_instagram_accounts": ok(data=[{"id": "17", "username": "lume"}]),
            "media": ok(id="c1", uri="https://rupload.facebook.com/ig-api-upload/v27.0/c1"),
            "upload": ok(success=True),
            "c1": [ok(status_code="IN_PROGRESS"), ok(status_code="FINISHED")],
            "media_publish": ok(id="m1"),
            "m1": ok(permalink="https://www.instagram.com/reel/abc/"),
        }
        replies |= changes
        self.replies = {name: r if isinstance(r, list) else [r] for name, r in replies.items()}
        self.requests: list[tuple[str, httpx.Request]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        uploading = request.url.host == "rupload.facebook.com"
        name = "upload" if uploading else request.url.path.rsplit("/", 1)[-1]
        self.requests.append((name, request))
        queue = self.replies[name]
        reply = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(reply, Exception):
            raise reply
        return reply

    def sent(self, name: str) -> list[httpx.Request]:
        return [request for sent_name, request in self.requests if sent_name == name]


def ok(**body: object) -> httpx.Response:
    return httpx.Response(200, json=body)


def refused(code: int, message: str) -> httpx.Response:
    return httpx.Response(400, json={"error": {"message": message, "code": code}})


def connect(graph: FakeGraph) -> InstagramClient:
    http = httpx.Client(transport=httpx.MockTransport(graph))
    return InstagramClient("secret-token", http, poll_seconds=0)


@pytest.fixture
def video(tmp_path: Path) -> Path:
    path = tmp_path / "ready.mp4"
    path.write_bytes(CONTENT)
    return path


def test_uploads_and_publishes_a_reel(video: Path) -> None:
    graph = FakeGraph()
    steps: list[float] = []

    link = connect(graph).publish(video, "reels", "Hello #lume", steps.append)

    assert link == "https://www.instagram.com/reel/abc/"
    assert json.loads(graph.sent("media")[0].content) == {
        "media_type": "REELS",
        "upload_type": "resumable",
        "caption": "Hello #lume",
    }
    assert graph.sent("media")[0].url == "https://graph.facebook.com/v27.0/17/media"
    upload = graph.sent("upload")[0]
    assert upload.url == "https://rupload.facebook.com/ig-api-upload/v27.0/c1"
    assert upload.headers["authorization"] == "OAuth secret-token"
    assert (upload.headers["offset"], upload.headers["file_size"]) == ("0", str(len(CONTENT)))
    assert upload.headers["content-length"] == str(len(CONTENT))
    assert upload.content == CONTENT
    assert json.loads(graph.sent("media_publish")[0].content) == {"creation_id": "c1"}
    assert steps == sorted(steps)
    assert steps[-1] == 1


def test_sends_stories_without_a_caption(video: Path) -> None:
    graph = FakeGraph()
    connect(graph).publish(video, "stories", "ignored", lambda _: None)
    assert json.loads(graph.sent("media")[0].content) == {
        "media_type": "STORIES",
        "upload_type": "resumable",
    }


def test_explains_a_rejected_token() -> None:
    graph = FakeGraph(assigned_instagram_accounts=refused(190, "Session has expired"))
    with pytest.raises(InstagramError, match=EXPIRED_TOKEN_MESSAGE):
        connect(graph).account()


def test_explains_a_token_without_an_account() -> None:
    with pytest.raises(InstagramError, match=NO_ACCOUNT_MESSAGE):
        connect(FakeGraph(assigned_instagram_accounts=ok(data=[]))).account()


@pytest.mark.parametrize(
    "reply",
    [
        ok(success=False),
        httpx.Response(400, json={"debug_info": {"type": "ProcessingFailedError"}}),
        httpx.WriteTimeout("slow"),
    ],
)
def test_does_not_publish_after_a_failed_upload(video: Path, reply: Reply) -> None:
    graph = FakeGraph(upload=reply)
    with pytest.raises(InstagramError, match=UPLOAD_MESSAGE):
        connect(graph).publish(video, "reels", "", lambda _: None)
    assert len(graph.sent("upload")) == UPLOAD_ATTEMPTS
    assert graph.sent("media_publish") == []


def test_retries_an_upload_that_instagram_failed_to_process(video: Path) -> None:
    failed = httpx.Response(400, json={"debug_info": {"type": "ProcessingFailedError"}})
    graph = FakeGraph(upload=[failed, failed, ok(success=True)])

    link = connect(graph).publish(video, "reels", "Hello", lambda _: None)

    assert link == "https://www.instagram.com/reel/abc/"
    assert len(graph.sent("media")) == 3
    assert len(graph.sent("media_publish")) == 1


def test_shows_why_instagram_refused_the_video(video: Path) -> None:
    graph = FakeGraph(c1=ok(status_code="ERROR", status="Error: unsupported format"))
    with pytest.raises(InstagramError, match="unsupported format"):
        connect(graph).publish(video, "reels", "", lambda _: None)
    assert graph.sent("media_publish") == []


def test_gives_up_when_processing_never_ends(video: Path) -> None:
    graph = FakeGraph(c1=ok(status_code="IN_PROGRESS"))
    with pytest.raises(InstagramError, match=TOO_SLOW_MESSAGE):
        connect(graph).publish(video, "reels", "", lambda _: None)
    assert graph.sent("media_publish") == []


def test_survives_one_lost_status_answer(video: Path) -> None:
    graph = FakeGraph(c1=[httpx.ConnectError("offline"), ok(status_code="FINISHED")])
    assert connect(graph).publish(video, "reels", "", lambda _: None)


@pytest.mark.parametrize("reply", [httpx.ReadTimeout("slow"), httpx.Response(500, text="oops")])
def test_never_repeats_a_publish_with_an_unknown_outcome(video: Path, reply: Reply) -> None:
    graph = FakeGraph(media_publish=reply)
    with pytest.raises(InstagramError, match=PUBLISH_UNKNOWN_MESSAGE):
        connect(graph).publish(video, "reels", "", lambda _: None)
    assert len(graph.sent("media_publish")) == 1


def test_a_published_video_without_a_link_is_still_a_success(video: Path) -> None:
    graph = FakeGraph(m1=refused(100, "no permalink"))
    assert connect(graph).publish(video, "stories", "", lambda _: None) is None


def test_lists_recent_posts_with_their_covers() -> None:
    video_post = {
        "id": "m1",
        "permalink": "https://www.instagram.com/reel/abc/",
        "timestamp": "2026-12-15T20:01:19+0000",
        "media_type": "VIDEO",
        "thumbnail_url": "https://cdn.example/cover.jpg",
        "media_url": "https://cdn.example/video.mp4",
        "like_count": 9,
        "comments_count": 2,
    }
    photo = {
        **video_post,
        "id": "m2",
        "media_type": "IMAGE",
        "caption": "Hello",
        "media_url": "https://cdn.example/photo.jpg",
    }
    del photo["thumbnail_url"], photo["like_count"]
    graph = FakeGraph(media=ok(data=[video_post, photo]))

    posts = connect(graph).posts()

    assert [(post.id, post.caption, post.image_url) for post in posts] == [
        ("m1", "", "https://cdn.example/cover.jpg"),
        ("m2", "Hello", "https://cdn.example/photo.jpg"),
    ]
    assert [(post.likes, post.comments) for post in posts] == [(9, 2), (None, 2)]
    assert graph.sent("media")[0].url.params["limit"] == "12"
