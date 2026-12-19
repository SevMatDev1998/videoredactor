import time
from collections.abc import Iterator
from pathlib import Path

import httpx
from pydantic import BaseModel, ValidationError

from app.schemas import InstagramAccount, InstagramPost, PublishTarget
from app.transcription import ProgressCallback

VERSION = "v27.0"
API = f"https://graph.facebook.com/{VERSION}"
UPLOAD_API = f"https://rupload.facebook.com/ig-api-upload/{VERSION}"
UPLOAD_TIMEOUT_SECONDS = 300
UPLOAD_CHUNK_BYTES = 256 * 1024
UPLOAD_ATTEMPTS = 3
UPLOAD_SHARE = 0.5
POLL_SECONDS = 10
POLL_ATTEMPTS = 60
INVALID_TOKEN_CODE = 190
RECENT_POSTS = 12

EXPIRED_TOKEN_MESSAGE = "Токен Instagram не подошел или отозван. Получи новый и обнови его в .env"
NO_ACCOUNT_MESSAGE = "К токену не подключен аккаунт Instagram. Получи новый токен"
OFFLINE_MESSAGE = "Нет связи с Instagram, попробуй еще раз"
UNEXPECTED_MESSAGE = "Instagram прислал непонятный ответ, попробуй еще раз"
UPLOAD_MESSAGE = "Не удалось загрузить ролик в Instagram. Он не опубликован, попробуй еще раз"
TOO_SLOW_MESSAGE = "Instagram слишком долго обрабатывает ролик. Он не опубликован, попробуй позже"
PUBLISH_UNKNOWN_MESSAGE = (
    "Instagram не ответил при публикации. Проверь профиль, ролик мог уже появиться"
)


class InstagramError(Exception):
    pass


class GraphError(BaseModel):
    message: str = ""
    code: int = 0


class GraphPost(BaseModel):
    id: str
    permalink: str
    timestamp: str
    media_type: str
    caption: str = ""
    thumbnail_url: str | None = None
    media_url: str | None = None
    like_count: int | None = None
    comments_count: int | None = None


class GraphReply(BaseModel):
    error: GraphError | None = None
    id: str = ""
    status_code: str = ""
    status: str = ""
    permalink: str | None = None
    success: bool = False
    data: list[InstagramAccount | GraphPost] = []


class InstagramClient:
    def __init__(self, token: str, http: httpx.Client, poll_seconds: float = POLL_SECONDS) -> None:
        self._token = token
        self._http = http
        self._poll_seconds = poll_seconds

    def account(self) -> InstagramAccount:
        found = self._send(
            "GET",
            "me/assigned_instagram_accounts",
            params={"fields": "id,username,followers_count"},
        ).data
        accounts = [item for item in found if isinstance(item, InstagramAccount)]
        if not accounts:
            raise InstagramError(NO_ACCOUNT_MESSAGE)
        return accounts[0]

    def posts(self) -> list[InstagramPost]:
        fields = (
            "id,permalink,timestamp,media_type,caption,thumbnail_url,media_url,"
            "like_count,comments_count"
        )
        found = self._send(
            "GET",
            f"{self.account().id}/media",
            params={"fields": fields, "limit": str(RECENT_POSTS)},
        ).data
        return [
            InstagramPost(
                id=post.id,
                permalink=post.permalink,
                timestamp=post.timestamp,
                caption=post.caption,
                image_url=post.thumbnail_url if post.media_type == "VIDEO" else post.media_url,
                likes=post.like_count,
                comments=post.comments_count,
            )
            for post in found
            if isinstance(post, GraphPost)
        ]

    def publish(
        self, video: Path, target: PublishTarget, caption: str, on_progress: ProgressCallback
    ) -> str | None:
        user_id = self.account().id
        container = {"media_type": target.upper(), "upload_type": "resumable"}
        if target == "reels" and caption:
            container["caption"] = caption
        container_id = self._uploaded(video, f"{user_id}/media", container, on_progress)
        self._wait_until_processed(container_id, on_progress)
        try:
            response = self._request(
                "POST", f"{user_id}/media_publish", json={"creation_id": container_id}
            )
        except httpx.HTTPError as exc:
            raise InstagramError(PUBLISH_UNKNOWN_MESSAGE) from exc
        if response.is_server_error:
            raise InstagramError(PUBLISH_UNKNOWN_MESSAGE)
        media_id = self._created(self._accepted(response))
        on_progress(1.0)
        return self._permalink(media_id)

    def _uploaded(
        self, video: Path, path: str, container: dict[str, str], on_progress: ProgressCallback
    ) -> str:
        for attempt in range(1, UPLOAD_ATTEMPTS + 1):
            container_id = self._created(self._send("POST", path, json=container))
            try:
                self._upload(video, container_id, on_progress)
                return container_id
            except InstagramError:
                if attempt == UPLOAD_ATTEMPTS:
                    raise
                time.sleep(self._poll_seconds)
        raise InstagramError(UPLOAD_MESSAGE)

    def _upload(self, video: Path, container_id: str, on_progress: ProgressCallback) -> None:
        size = video.stat().st_size

        def chunks() -> Iterator[bytes]:
            sent = 0
            with video.open("rb") as source:
                while chunk := source.read(UPLOAD_CHUNK_BYTES):
                    yield chunk
                    sent += len(chunk)
                    on_progress(UPLOAD_SHARE * sent / size)

        try:
            response = self._http.post(
                f"{UPLOAD_API}/{container_id}",
                content=chunks(),
                headers={
                    "Authorization": f"OAuth {self._token}",
                    "offset": "0",
                    "file_size": str(size),
                    "Content-Length": str(size),
                },
                timeout=UPLOAD_TIMEOUT_SECONDS,
            )
            uploaded = response.is_success and self._parsed(response).success
        except httpx.HTTPError as exc:
            raise InstagramError(UPLOAD_MESSAGE) from exc
        if not uploaded:
            raise InstagramError(UPLOAD_MESSAGE)

    def _wait_until_processed(self, container_id: str, on_progress: ProgressCallback) -> None:
        for attempt in range(1, POLL_ATTEMPTS + 1):
            time.sleep(self._poll_seconds)
            on_progress(UPLOAD_SHARE + (1 - UPLOAD_SHARE) * attempt / (POLL_ATTEMPTS + 1))
            try:
                response = self._request(
                    "GET", container_id, params={"fields": "status_code,status"}
                )
            except httpx.HTTPError:
                continue
            if response.is_server_error:
                continue
            reply = self._accepted(response)
            if reply.status_code == "FINISHED":
                return
            if reply.status_code in ("ERROR", "EXPIRED"):
                raise InstagramError(f"Instagram не принял ролик: {reply.status}")
        raise InstagramError(TOO_SLOW_MESSAGE)

    def _permalink(self, media_id: str) -> str | None:
        try:
            return self._send("GET", media_id, params={"fields": "permalink"}).permalink
        except InstagramError:
            return None

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, str] | None = None,
        json: dict[str, str] | None = None,
    ) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._token}"}
        return self._http.request(
            method, f"{API}/{path}", params=params, json=json, headers=headers
        )

    def _send(
        self,
        method: str,
        path: str,
        params: dict[str, str] | None = None,
        json: dict[str, str] | None = None,
    ) -> GraphReply:
        try:
            return self._accepted(self._request(method, path, params, json))
        except httpx.HTTPError as exc:
            raise InstagramError(OFFLINE_MESSAGE) from exc

    def _parsed(self, response: httpx.Response) -> GraphReply:
        try:
            return GraphReply.model_validate_json(response.content)
        except ValidationError as exc:
            raise InstagramError(UNEXPECTED_MESSAGE) from exc

    def _accepted(self, response: httpx.Response) -> GraphReply:
        reply = self._parsed(response)
        if response.is_success:
            return reply
        error = reply.error or GraphError()
        if error.code == INVALID_TOKEN_CODE:
            raise InstagramError(EXPIRED_TOKEN_MESSAGE)
        raise InstagramError(f"Instagram отказал: {error.message or response.status_code}")

    def _created(self, reply: GraphReply) -> str:
        if not reply.id:
            raise InstagramError(UNEXPECTED_MESSAGE)
        return reply.id
