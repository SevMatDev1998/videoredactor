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

from app.api import build_router
from app.cleanup import RapidTextDetector, TextDetector, VisionTextDetector
from app.config import Settings, get_settings
from app.diarization import Diarizer, PyannoteDiarizer
from app.inpaint import Inpainter, LamaInpainter
from app.jobs import JobRunner, JobStore, JobWorker
from app.schemas import TextReader
from app.transcription import Transcriber, WhisperTranscriber
from app.translation import OllamaTranslator, Translator
from app.tts import LocalSpeaker, Speaker
from app.uploads import clear_dir, too_large_detail
from app.youtube import Downloader, YtDlpDownloader

MULTIPART_OVERHEAD_BYTES = 64 * 1024
TRANSLATION_TIMEOUT_SECONDS = 300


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


def create_app(
    settings: Settings | None = None,
    transcriber: Transcriber | None = None,
    diarizer: Diarizer | None = None,
    translator: Translator | None = None,
    speaker: Speaker | None = None,
    downloader: Downloader | None = None,
    text_detectors: Mapping[TextReader, TextDetector] | None = None,
    inpainter: Inpainter | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    store = JobStore()
    diarizer = diarizer or default_diarizer(settings)
    speaker = speaker or LocalSpeaker(settings)
    runner = JobRunner(
        store,
        transcriber or WhisperTranscriber(settings),
        settings.work_dir,
        diarizer=diarizer,
        translator=translator or default_translator(settings),
        render_ffmpeg=settings.ffmpeg_render,
        speaker=speaker,
        downloader=downloader or YtDlpDownloader(),
        text_detectors=text_detectors or default_text_detectors(settings),
        inpainter=inpainter or LamaInpainter(settings.lama_model),
    )
    worker = JobWorker(runner)
    max_request_bytes = settings.max_upload_bytes + MULTIPART_OVERHEAD_BYTES

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        clear_dir(settings.work_dir)
        worker.start()
        yield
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

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )
    app.include_router(build_router(settings, store, worker, diarizer is not None, speaker))
    if settings.frontend_dist and settings.frontend_dist.is_dir():
        app.mount("/", SinglePageApp(directory=settings.frontend_dist, html=True), name="frontend")
    return app


app = create_app()
