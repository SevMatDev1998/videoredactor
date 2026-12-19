import secrets
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.types import Scope

from app.analytics import GoogleAnalytics, service_account_token
from app.api import build_router
from app.auth import LOGIN_REQUIRED_MESSAGE, SESSION_COOKIE, is_allowed
from app.brand import BrandStore
from app.cleanup import RapidTextDetector, TextDetector, VisionTextDetector
from app.config import Settings, get_settings
from app.diarization import Diarizer, PyannoteDiarizer
from app.editor import EditorProject
from app.framing import FaceDetector, YunetFaceDetector
from app.inpaint import Inpainter, LamaInpainter
from app.instagram import InstagramClient
from app.jobs import SHUTDOWN_MESSAGE, JobQueue, JobRunner, JobStore, JobWorker
from app.publishing import Publisher, PublishQueue
from app.remote import WAITING, FileTable, JsonTable
from app.schemas import TextReader
from app.separation import RoformerSeparator, VoiceSeparator
from app.transcription import Transcriber, WhisperTranscriber
from app.translation import OllamaTranslator, Translator
from app.tts import LocalSpeaker, Speaker
from app.uploads import clear_dir, too_large_detail
from app.youtube import Downloader, YtDlpDownloader

MULTIPART_OVERHEAD_BYTES = 64 * 1024
TRANSLATION_TIMEOUT_SECONDS = 300
INSTAGRAM_TIMEOUT_SECONDS = 60
ANALYTICS_TIMEOUT_SECONDS = 30
JOBS_DIR = "jobs"


class SinglePageApp(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            is_page = "." not in path.rsplit("/", 1)[-1] and not path.startswith("api")
            if exc.status_code != status.HTTP_404_NOT_FOUND or not is_page:
                raise
            return await super().get_response("index.html", scope)


def default_diarizer(settings: Settings) -> Diarizer | None:
    return PyannoteDiarizer(settings) if settings.hf_token else None


def default_translator(settings: Settings) -> Translator:
    client = httpx.Client(base_url=settings.ollama_url, timeout=TRANSLATION_TIMEOUT_SECONDS)
    return OllamaTranslator(settings.translation_model, client)


def default_text_detectors(settings: Settings) -> dict[TextReader, TextDetector]:
    makers: dict[TextReader, Callable[[], TextDetector]] = {
        "vision": VisionTextDetector,
        "rapid": RapidTextDetector,
    }
    return {reader: makers[reader]() for reader in settings.text_readers}


def default_publisher(settings: Settings) -> Publisher | None:
    token = settings.instagram_token.get_secret_value().strip()
    if not token:
        return None
    return InstagramClient(token, httpx.Client(timeout=INSTAGRAM_TIMEOUT_SECONDS))


def default_analytics(settings: Settings) -> GoogleAnalytics | None:
    key = settings.ga_key.get_secret_value().strip()
    if not key or not settings.ga_property_id:
        return None
    return GoogleAnalytics(
        settings.ga_property_id,
        settings.ga_site,
        service_account_token(key),
        httpx.Client(timeout=ANALYTICS_TIMEOUT_SECONDS),
    )


def fail_interrupted(store: JobStore, project: EditorProject) -> None:
    state = project.read()
    for job_id in state.edits if state else []:
        job = store.get(job_id)
        if job and job.status in WAITING:
            store.update(job_id, status="failed", error=SHUTDOWN_MESSAGE)


def build_runner(
    settings: Settings,
    store: JobStore,
    transcriber: Transcriber | None = None,
    diarizer: Diarizer | None = None,
    translator: Translator | None = None,
    speaker: Speaker | None = None,
    downloader: Downloader | None = None,
    text_detectors: Mapping[TextReader, TextDetector] | None = None,
    inpainter: Inpainter | None = None,
    separator: VoiceSeparator | None = None,
    face_detector: FaceDetector | None = None,
) -> JobRunner:
    return JobRunner(
        store,
        transcriber or WhisperTranscriber(settings),
        settings.work_dir,
        diarizer=diarizer or default_diarizer(settings),
        translator=translator or default_translator(settings),
        render_ffmpeg=settings.ffmpeg_render,
        speaker=speaker or LocalSpeaker(settings),
        downloader=downloader or YtDlpDownloader(),
        text_detectors=text_detectors or default_text_detectors(settings),
        inpainter=inpainter or LamaInpainter(settings.lama_model),
        separator=separator or RoformerSeparator(),
        face_detector=face_detector or YunetFaceDetector(settings.face_model),
    )


def create_app(
    settings: Settings | None = None,
    transcriber: Transcriber | None = None,
    diarizer: Diarizer | None = None,
    translator: Translator | None = None,
    speaker: Speaker | None = None,
    downloader: Downloader | None = None,
    text_detectors: Mapping[TextReader, TextDetector] | None = None,
    inpainter: Inpainter | None = None,
    store: JobStore | None = None,
    queue: JobQueue | None = None,
    publisher: Publisher | None = None,
    project: EditorProject | None = None,
    brands: BrandStore | None = None,
    analytics: GoogleAnalytics | None = None,
    separator: VoiceSeparator | None = None,
    face_detector: FaceDetector | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    jobs_dir = settings.work_dir / JOBS_DIR
    project = project or EditorProject(settings.work_dir)
    brands = brands or BrandStore(settings.work_dir)
    store = store or JobStore(JsonTable(FileTable(jobs_dir)))
    speaker = speaker or LocalSpeaker(settings)
    worker: JobWorker | None = None
    if queue is None:
        diarizer = diarizer or default_diarizer(settings)
        can_diarize = diarizer is not None
        runner = build_runner(
            settings,
            store,
            transcriber,
            diarizer,
            translator,
            speaker,
            downloader,
            text_detectors,
            inpainter,
            separator,
            face_detector,
        )
        worker = JobWorker(runner)
        queue = worker
    else:
        can_diarize = bool(settings.hf_token)
    publisher = publisher or default_publisher(settings)
    publishing = PublishQueue(store, publisher) if publisher else None
    max_request_bytes = settings.max_upload_bytes + MULTIPART_OVERHEAD_BYTES
    session_key = settings.session_key.get_secret_value() or secrets.token_hex(32)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if settings.clear_work_dir:
            clear_dir(
                settings.work_dir,
                lambda path: path == jobs_dir or project.owns(path) or brands.owns(path),
            )
            if jobs_dir.is_dir():
                clear_dir(jobs_dir, project.owns)
            fail_interrupted(store, project)
        else:
            settings.work_dir.mkdir(parents=True, exist_ok=True)
        if worker:
            worker.start()
        yield
        if worker:
            worker.stop()

    app = FastAPI(title="Videotranslator", lifespan=lifespan)

    @app.middleware("http")
    async def reject_oversized_requests(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > max_request_bytes:
            return JSONResponse(
                {"detail": too_large_detail(settings.max_upload_mb)},
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            )
        return await call_next(request)

    @app.middleware("http")
    async def require_login(request: Request, call_next: RequestResponseEndpoint) -> Response:
        cookie = request.cookies.get(SESSION_COOKIE)
        if is_allowed(request.url.path, cookie, settings.login, session_key):
            return await call_next(request)
        return JSONResponse(
            {"detail": LOGIN_REQUIRED_MESSAGE}, status_code=status.HTTP_401_UNAUTHORIZED
        )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )
    app.include_router(
        build_router(
            settings,
            store,
            queue,
            can_diarize,
            speaker,
            project,
            brands,
            session_key,
            publishing,
            analytics or default_analytics(settings),
        )
    )
    if settings.frontend_dist and settings.frontend_dist.is_dir():
        app.mount("/", SinglePageApp(directory=settings.frontend_dist, html=True), name="frontend")
    return app


app = create_app()
