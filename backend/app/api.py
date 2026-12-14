import os
import re
import secrets
import shutil
import threading
import uuid
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import TypeAdapter, ValidationError

from app.auth import clear_session, set_session
from app.config import Settings
from app.jobs import ENGLISH_ONLY_MESSAGE, JobQueue, JobStore
from app.reels import clip_range_error
from app.schemas import (
    CleanMode,
    DownloadMode,
    Job,
    Language,
    Region,
    TargetLanguage,
    TextReader,
    Voice,
)
from app.subtitles import to_srt, to_txt
from app.tts import SAMPLE_TEXT, Speaker, SpeechError
from app.uploads import (
    ALLOWED_EXTENSIONS,
    IMAGE_EXTENSIONS,
    MUSIC_EXTENSIONS,
    FileTooLarge,
    UnsupportedFileType,
    save_upload,
    too_large_detail,
)
from app.youtube import is_supported_url

ExportFormat = Literal["srt", "txt"]
DEFAULT_MUSIC_VOLUME = 0.15
MusicVolume = Annotated[float, Form(ge=0, le=1)]

UNSAFE_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
MAX_TITLE_LENGTH = 120


def output_filename(job: Job, suffix: str) -> str:
    title = " ".join(UNSAFE_FILENAME.sub(" ", job.title or "").split())[:MAX_TITLE_LENGTH]
    return f"{title or f'{job.kind}-{job.id}'}{suffix}"


def link_or_copy(source: Path, target: Path) -> None:
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


REGIONS = TypeAdapter(list[Region])


MEDIA_TYPES: dict[ExportFormat, str] = {
    "srt": "application/x-subrip; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
}


def build_router(
    settings: Settings,
    store: JobStore,
    worker: JobQueue,
    can_diarize: bool,
    speaker: Speaker,
    session_key: str = "",
) -> APIRouter:
    router = APIRouter(prefix="/api")
    sample_lock = threading.Lock()

    async def save(file: UploadFile, allowed: frozenset[str] = ALLOWED_EXTENSIONS) -> Path:
        try:
            return await save_upload(file, settings.work_dir, settings.max_upload_bytes, allowed)
        except UnsupportedFileType as exc:
            names = ", ".join(sorted(ext.lstrip(".") for ext in allowed))
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                f"Неподдерживаемый формат файла. Подходят: {names}",
            ) from exc
        except FileTooLarge as exc:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE, too_large_detail(settings.max_upload_mb)
            ) from exc

    async def save_music(music: UploadFile | None, *uploaded: Path) -> Path | None:
        if music is None:
            return None
        try:
            return await save(music, MUSIC_EXTENSIONS)
        except HTTPException:
            for path in uploaded:
                path.unlink(missing_ok=True)
            raise

    def find_job(job_id: str) -> Job:
        job = store.get(job_id)
        if job is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Задача не найдена")
        return job

    @router.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @router.post("/jobs", status_code=status.HTTP_202_ACCEPTED)
    async def create_job(
        file: Annotated[UploadFile, File()],
        language: Annotated[Language, Form()] = "auto",
        diarize: Annotated[bool, Form()] = True,
        translate_to: Annotated[TargetLanguage | None, Form()] = None,
    ) -> Job:
        media = await save(file)
        job = store.create(language, diarize=diarize and can_diarize, translate_to=translate_to)
        worker.submit(job.id, media)
        return job

    @router.post("/reels", status_code=status.HTTP_202_ACCEPTED)
    async def create_reel(
        video: Annotated[UploadFile, File()],
        image: Annotated[UploadFile, File()],
        language: Annotated[Language, Form()] = "auto",
        translate_to: Annotated[TargetLanguage | None, Form()] = None,
    ) -> Job:
        media = await save(video)
        try:
            picture = await save(image, IMAGE_EXTENSIONS)
        except HTTPException:
            media.unlink(missing_ok=True)
            raise
        job = store.create(language, kind="reel", translate_to=translate_to)
        worker.submit(job.id, media, picture)
        return job

    def downloaded_video(source_job: str) -> Path:
        source = find_job(source_job)
        output = worker.output_path(source)
        if source.kind != "download" or source.download_mode != "video" or not output.exists():
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Для отрывка нужно скачанное видео"
            )
        media = settings.work_dir / f"{uuid.uuid4().hex}.mp4"
        link_or_copy(output, media)
        return media

    def enabled_reader(reader: TextReader | None) -> TextReader:
        if reader is None:
            return settings.text_readers[0]
        if reader not in settings.text_readers:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Этот способ поиска текста выключен на сервере",
            )
        return reader

    @router.get("/text-readers")
    def list_text_readers() -> list[TextReader]:
        return settings.text_readers

    @router.post("/cleanups/scan", status_code=status.HTTP_202_ACCEPTED)
    async def scan_for_cleanup(
        video: Annotated[UploadFile, File()],
        mode: Annotated[CleanMode, Form()] = "quality",
        reader: Annotated[TextReader | None, Form()] = None,
    ) -> Job:
        text_reader = enabled_reader(reader)
        media = await save(video)
        job = store.create("auto", kind="scan", clean_mode=mode, text_reader=text_reader)
        worker.submit(job.id, media)
        return job

    @router.post("/cleanups", status_code=status.HTTP_202_ACCEPTED)
    def create_cleanup(
        source_job: Annotated[str, Form()],
        regions: Annotated[str, Form()],
        mode: Annotated[CleanMode, Form()] = "quality",
    ) -> Job:
        source = find_job(source_job)
        output = worker.output_path(source)
        if source.kind != "scan" or source.status != "done" or not output.exists():
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Сначала найди текст и лого в видео"
            )
        try:
            chosen = REGIONS.validate_json(regions)
        except ValidationError as exc:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Не получилось прочитать отмеченные места"
            ) from exc
        if not chosen:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Отметь, что убрать")
        media = settings.work_dir / f"{uuid.uuid4().hex}.mp4"
        link_or_copy(output, media)
        job = store.create("auto", kind="cleanup", regions=chosen, clean_mode=mode)
        worker.submit(job.id, media)
        return job

    @router.post("/login", status_code=status.HTTP_204_NO_CONTENT)
    def log_in(
        request: Request,
        response: Response,
        login: Annotated[str, Form()] = "",
        password: Annotated[str, Form()] = "",
    ) -> None:
        expected = settings.password.get_secret_value()
        if not settings.login or not expected:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Вход не настроен на сервере")
        same_login = secrets.compare_digest(login.encode(), settings.login.encode())
        same_password = secrets.compare_digest(password.encode(), expected.encode())
        if not (same_login and same_password):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверный логин или пароль")
        set_session(response, request, settings.login, session_key)

    @router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
    def log_out(response: Response) -> None:
        clear_session(response)

    @router.post("/downloads", status_code=status.HTTP_202_ACCEPTED)
    def create_download(
        url: Annotated[str, Form()], mode: Annotated[DownloadMode, Form()] = "video"
    ) -> Job:
        if not is_supported_url(url):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Нужна ссылка на YouTube или Instagram"
            )
        job = store.create("auto", kind="download", source_url=url.strip(), download_mode=mode)
        worker.submit(job.id)
        return job

    @router.post("/clips", status_code=status.HTTP_202_ACCEPTED)
    async def create_clip(
        start: Annotated[float, Form()],
        end: Annotated[float, Form()],
        video: Annotated[UploadFile | None, File()] = None,
        source_job: Annotated[str | None, Form()] = None,
        language: Annotated[Language, Form()] = "auto",
        translate_to: Annotated[TargetLanguage | None, Form()] = None,
        music: Annotated[UploadFile | None, File()] = None,
        music_volume: MusicVolume = DEFAULT_MUSIC_VOLUME,
    ) -> Job:
        if problem := clip_range_error(start, end):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
        if video is not None:
            media = await save(video)
        elif source_job:
            media = downloaded_video(source_job)
        else:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Загрузи видео")
        track = await save_music(music, media)
        job = store.create(
            language,
            kind="clip",
            clip_start=start,
            clip_end=end,
            translate_to=translate_to,
            music_volume=music_volume if track else None,
        )
        worker.submit(job.id, media, music=track)
        return job

    @router.post("/edits", status_code=status.HTTP_202_ACCEPTED)
    async def create_edit(
        source_job: Annotated[str, Form()],
        start: Annotated[float, Form()],
        end: Annotated[float, Form()],
        translate_to: Annotated[TargetLanguage | None, Form()] = None,
        clean: Annotated[bool, Form()] = False,
        clean_mode: Annotated[CleanMode, Form()] = "quality",
        voice: Annotated[Voice | None, Form()] = None,
        reader: Annotated[TextReader | None, Form()] = None,
        music: Annotated[UploadFile | None, File()] = None,
        music_volume: MusicVolume = DEFAULT_MUSIC_VOLUME,
    ) -> Job:
        text_reader = enabled_reader(reader)
        if problem := clip_range_error(start, end):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
        if voice and translate_to not in (None, "en"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, ENGLISH_ONLY_MESSAGE)
        media = downloaded_video(source_job)
        track = await save_music(music, media)
        job = store.create(
            "auto",
            kind="edit",
            clip_start=start,
            clip_end=end,
            translate_to=translate_to,
            clean=clean,
            clean_mode=clean_mode,
            text_reader=text_reader,
            voice=voice,
            music_volume=music_volume if track else None,
        )
        worker.submit(job.id, media, music=track)
        return job

    @router.post("/voiceovers", status_code=status.HTTP_202_ACCEPTED)
    async def create_voiceover(
        image: Annotated[UploadFile, File()],
        text: Annotated[str, Form()],
        voice: Annotated[Voice, Form()] = "kokoro-female",
        music: Annotated[UploadFile | None, File()] = None,
        music_volume: MusicVolume = DEFAULT_MUSIC_VOLUME,
    ) -> Job:
        script = text.strip()
        if not script:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Добавь текст для озвучки")
        picture = await save(image, IMAGE_EXTENSIONS)
        track = await save_music(music, picture)
        job = store.create(
            "en",
            kind="voiceover",
            text=script,
            voice=voice,
            music_volume=music_volume if track else None,
        )
        worker.submit(job.id, picture, music=track)
        return job

    @router.get("/voices/{voice}/sample", response_class=FileResponse)
    def voice_sample(voice: Voice) -> FileResponse:
        sample = settings.voice_cache_dir / f"sample-{voice}.wav"
        with sample_lock:
            if not sample.is_file():
                sample.parent.mkdir(parents=True, exist_ok=True)
                partial = sample.with_name(f"{sample.stem}.partial.wav")
                try:
                    speaker.speak(SAMPLE_TEXT, voice, partial)
                except SpeechError as exc:
                    partial.unlink(missing_ok=True)
                    raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
                partial.replace(sample)
        return FileResponse(sample, media_type="audio/wav")

    @router.get("/jobs/{job_id}")
    def get_job(job_id: str) -> Job:
        return find_job(job_id)

    @router.get("/jobs/{job_id}/video", response_class=FileResponse)
    def download_video(job_id: str) -> FileResponse:
        job = find_job(job_id)
        output = worker.output_path(job)
        if job.kind == "transcript":
            raise HTTPException(status.HTTP_404_NOT_FOUND, "У этой задачи нет видео")
        if job.status != "done" or not output.exists():
            raise HTTPException(status.HTTP_409_CONFLICT, "Ролик еще не готов")
        media_type = "audio/mp4" if output.suffix == ".m4a" else "video/mp4"
        return FileResponse(
            output, media_type=media_type, filename=output_filename(job, output.suffix)
        )

    @router.get("/jobs/{job_id}/{export_format}", response_class=PlainTextResponse)
    def download(
        job_id: str, export_format: ExportFormat, original: bool = False
    ) -> PlainTextResponse:
        job = find_job(job_id)
        if job.status != "done":
            raise HTTPException(status.HTTP_409_CONFLICT, "Задача еще не готова")
        translated = not original and any(seg.translation for seg in job.segments)
        render = to_srt if export_format == "srt" else to_txt
        suffix = f".{job.translate_to}" if translated else ""
        filename = f"{job.id}{suffix}.{export_format}"
        return PlainTextResponse(
            render(job.segments, use_translation=translated),
            media_type=MEDIA_TYPES[export_format],
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    return router
