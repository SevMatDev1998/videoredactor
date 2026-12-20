import os
import re
import secrets
import shutil
import threading
import unicodedata
import uuid
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import TypeAdapter, ValidationError

from app.analytics import AnalyticsError, GoogleAnalytics
from app.auth import clear_session, set_session
from app.brand import BrandStore
from app.cleanup import CleanupError, probe_duration
from app.config import Settings
from app.editor import EditorProject
from app.instagram import InstagramError
from app.jobs import ENGLISH_ONLY_MESSAGE, JobQueue, JobStore, brand_path, heading_path
from app.publishing import MAX_CAPTION_LENGTH, PUBLISHABLE_KINDS, PublishQueue, video_error
from app.reels import RenderError, clip_range_error, cut_audio
from app.remote import WAITING
from app.schemas import (
    Brand,
    BrandName,
    BrandOpacity,
    BrandPlace,
    BrandSize,
    CleanMode,
    DownloadMode,
    Frame,
    Heading,
    InstagramAccount,
    InstagramPost,
    Job,
    Language,
    OwnPlace,
    PublishTarget,
    Rect,
    Region,
    SiteStats,
    TargetLanguage,
    TextReader,
    Track,
    Voice,
)
from app.subtitles import to_srt, to_txt
from app.tts import SAMPLE_TEXT, Speaker, SpeechError
from app.uploads import (
    ALLOWED_EXTENSIONS,
    IMAGE_EXTENSIONS,
    MUSIC_EXTENSIONS,
    VIDEO_EXTENSIONS,
    FileTooLarge,
    UnsupportedFileType,
    save_upload,
    too_large_detail,
)
from app.youtube import is_supported_url

ExportFormat = Literal["srt", "txt"]
DEFAULT_MUSIC_VOLUME = 0.15
DEFAULT_VOICE: Voice = "kokoro-female"
UNREADABLE_TEXT_MESSAGE = "Голоса читают только английский текст"
MUSIC_RANGE_MESSAGE = "Проверь начало и конец музыки: они должны быть внутри трека"
OTHER_REEL_MESSAGE = "В редакторе уже открыт другой ролик. Обнови страницу"
REEL_IN_WORK_MESSAGE = "Ролик еще делается, подожди немного"
REEL_PUBLISHING_MESSAGE = "Ролик публикуется, подожди немного"
REEL_ERASED_MESSAGE = "Этот ролик удален, потому что начат новый"
MusicVolume = Annotated[float, Form(ge=0, le=1)]
Zoom = Annotated[float, Form(ge=1, le=2)]
CROP_MESSAGE = "Выбери область кадра внутри видео"
OWN_VIDEO_MESSAGE = "Свое видео не загрузилось, выбери файл еще раз"
HEADING_MESSAGE = "Проверь заголовок: текст до 120 знаков и время больше нуля"

UNSAFE_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
MAX_TITLE_LENGTH = 120
BRAND_LAYER_EXTENSIONS = frozenset({".png"})


def output_filename(job: Job, suffix: str) -> str:
    title = " ".join(UNSAFE_FILENAME.sub(" ", job.title or "").split())[:MAX_TITLE_LENGTH]
    return f"{title or f'{job.kind}-{job.id}'}{suffix}"


def is_readable(text: str) -> bool:
    letters = [char for char in text if char.isalpha()]
    return bool(letters) and all(unicodedata.name(char, "").startswith("LATIN") for char in letters)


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
    project: EditorProject,
    brands: BrandStore,
    session_key: str = "",
    publishing: PublishQueue | None = None,
    analytics: GoogleAnalytics | None = None,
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

    def trim_music(track: Path, start: float, end: float | None) -> Path:
        try:
            if not 0 <= start < probe_duration(track) or (end is not None and not end > start):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, MUSIC_RANGE_MESSAGE)
            piece = settings.work_dir / f"{uuid.uuid4().hex}.m4a"
            cut_audio(track, start, end, piece, settings.ffmpeg_render)
            return piece
        except (CleanupError, RenderError) as exc:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Не удалось прочитать файл с музыкой"
            ) from exc
        finally:
            track.unlink(missing_ok=True)

    async def save_music(
        music: UploadFile | None, start: float, end: float | None, *uploaded: Path | None
    ) -> Path | None:
        if music is None:
            return None
        try:
            track = await save(music, MUSIC_EXTENSIONS)
            if start == 0 and end is None:
                return track
            return await run_in_threadpool(trim_music, track, start, end)
        except HTTPException:
            for path in uploaded:
                if path:
                    path.unlink(missing_ok=True)
            raise

    async def save_layer(brand: UploadFile | None, *uploaded: Path | None) -> Path | None:
        if brand is None:
            return None
        try:
            return await save(brand, BRAND_LAYER_EXTENSIONS)
        except HTTPException:
            for path in uploaded:
                if path:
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

    @router.post("/sources", status_code=status.HTTP_202_ACCEPTED)
    async def create_source(video: Annotated[UploadFile, File()]) -> Job:
        media = await save(video, VIDEO_EXTENSIONS)
        created = store.create("auto", kind="download", download_mode="video")
        job = store.update(created.id, title=Path(video.filename or "").stem)
        worker.submit(job.id, media)
        return job

    @router.post("/splits", status_code=status.HTTP_202_ACCEPTED)
    async def create_split(file: Annotated[UploadFile, File()]) -> Job:
        media = await save(file)
        mode: DownloadMode = "video" if media.suffix in VIDEO_EXTENSIONS else "audio"
        created = store.create("auto", kind="split", download_mode=mode)
        job = store.update(created.id, title=Path(file.filename or "").stem)
        worker.submit(job.id, media)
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
        music_start: Annotated[float, Form()] = 0,
        music_end: Annotated[float | None, Form()] = None,
    ) -> Job:
        if problem := clip_range_error(start, end):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
        if video is not None:
            media = await save(video)
        elif source_job:
            media = downloaded_video(source_job)
        else:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Загрузи видео")
        track = await save_music(music, music_start, music_end, media)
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
        text: Annotated[str, Form()] = "",
        reader: Annotated[TextReader | None, Form()] = None,
        music: Annotated[UploadFile | None, File()] = None,
        music_volume: MusicVolume = DEFAULT_MUSIC_VOLUME,
        music_start: Annotated[float, Form()] = 0,
        music_end: Annotated[float | None, Form()] = None,
        brand: Annotated[UploadFile | None, File()] = None,
        remove_music: Annotated[bool, Form()] = False,
        frame: Annotated[Frame, Form()] = "fit",
        zoom: Zoom = 1.0,
        crop: Annotated[str | None, Form()] = None,
        heading: Annotated[str | None, Form()] = None,
        heading_layer: Annotated[UploadFile | None, File()] = None,
        own_video: Annotated[str | None, Form()] = None,
        own_place: Annotated[OwnPlace, Form()] = "end",
        crossfade: Annotated[bool, Form()] = True,
        own_start: Annotated[float | None, Form()] = None,
        own_end: Annotated[float | None, Form()] = None,
    ) -> Job:
        text_reader = enabled_reader(reader)
        area = crop_area(crop) if frame == "manual" else None
        titled = read_heading(heading, heading_layer)
        if own_video:
            check_own_video(own_video)
            own_problem = (
                clip_range_error(own_start or 0.0, own_end) if own_end is not None else None
            )
            if own_problem:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, own_problem)
        if problem := clip_range_error(start, end):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
        script = text.strip()
        if script:
            if not is_readable(script):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, UNREADABLE_TEXT_MESSAGE)
            voice = voice or DEFAULT_VOICE
            translate_to = None
        if voice and translate_to not in (None, "en"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, ENGLISH_ONLY_MESSAGE)
        media = downloaded_video(source_job)
        if any(edit.source_job != source_job for edit in project_edits()):
            media.unlink(missing_ok=True)
            raise HTTPException(status.HTTP_409_CONFLICT, OTHER_REEL_MESSAGE)
        track = await save_music(music, music_start, music_end, media)
        layer = await save_layer(brand, media, track)
        written = await save_layer(heading_layer if titled else None, media, track, layer)
        job = store.create(
            "auto",
            kind="edit",
            branded=layer is not None,
            remove_music=remove_music and voice is None,
            source_job=source_job,
            script=script,
            music_name=music.filename if music else None,
            music_start=music_start if music else None,
            music_end=music_end if music else None,
            clip_start=start,
            clip_end=end,
            translate_to=translate_to,
            clean=clean,
            clean_mode=clean_mode,
            text_reader=text_reader,
            text=script,
            voice=voice,
            music_volume=music_volume if track else None,
            frame=frame,
            zoom=zoom,
            crop=area,
            heading=titled,
            own_video=own_video or None,
            own_place=own_place,
            crossfade=crossfade,
            own_start=own_start if own_video else None,
            own_end=own_end if own_video else None,
        )
        if music and track:
            await music.seek(0)
            with music_path(job).open("wb") as kept:
                await run_in_threadpool(shutil.copyfileobj, music.file, kept)
        if layer:
            layer.replace(brand_path(settings.work_dir, job))
        if written:
            written.replace(heading_path(settings.work_dir, job))
        project.add(source_job, job.id, *([own_video] if own_video else []))
        worker.submit(job.id, media, music=track)
        return job

    def check_own_video(own_video: str) -> None:
        own = find_job(own_video)
        if own.kind != "download" or own.download_mode != "video":
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, OWN_VIDEO_MESSAGE)
        if not worker.output_path(own).exists():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, OWN_VIDEO_MESSAGE)

    def read_heading(heading: str | None, layer: UploadFile | None) -> Heading | None:
        if not heading:
            return None
        try:
            found = Heading.model_validate_json(heading)
        except ValidationError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, HEADING_MESSAGE) from exc
        if layer is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, HEADING_MESSAGE)
        return found

    def crop_area(crop: str | None) -> Rect:
        try:
            area = Rect.model_validate_json(crop or "")
        except ValidationError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, CROP_MESSAGE) from exc
        inside = area.x >= 0 and area.y >= 0 and area.x + area.w <= 1 and area.y + area.h <= 1
        if not inside or area.w <= 0 or area.h <= 0:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, CROP_MESSAGE)
        return area

    @router.post("/speech", status_code=status.HTTP_202_ACCEPTED)
    def create_speech(
        source_job: Annotated[str, Form()],
        start: Annotated[float, Form()],
        end: Annotated[float, Form()],
    ) -> Job:
        if problem := clip_range_error(start, end):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
        media = downloaded_video(source_job)
        job = store.create(
            "auto", kind="speech", source_job=source_job, clip_start=start, clip_end=end
        )
        worker.submit(job.id, media)
        return job

    def music_path(job: Job) -> Path:
        suffix = Path(job.music_name or "").suffix.lower()
        return settings.work_dir / f"{job.id}.music{suffix}"

    def project_edits() -> list[Job]:
        state = project.read()
        found = [store.get(job_id) for job_id in state.edits] if state else []
        return [job for job in found if job]

    @router.get("/editor")
    def current_edit() -> Job | None:
        edits = project_edits()
        return edits[-1] if edits else None

    @router.post("/editor/new", status_code=status.HTTP_204_NO_CONTENT)
    def start_new_reel() -> None:
        edits = project_edits()
        if any(job.status in WAITING for job in edits):
            raise HTTPException(status.HTTP_409_CONFLICT, REEL_IN_WORK_MESSAGE)
        if publishing and publishing.busy:
            raise HTTPException(status.HTTP_409_CONFLICT, REEL_PUBLISHING_MESSAGE)
        project.erase()
        for job in edits:
            store.update(job.id, status="failed", error=REEL_ERASED_MESSAGE)

    @router.get("/brand")
    def get_brand() -> Brand | None:
        return brands.read()

    @router.post("/brand")
    async def save_brand(
        name: Annotated[BrandName, Form()] = "",
        place: Annotated[BrandPlace, Form()] = "bottom",
        size: Annotated[BrandSize, Form()] = 0.15,
        opacity: Annotated[BrandOpacity, Form()] = 0.9,
        logo: Annotated[UploadFile | None, File()] = None,
    ) -> Brand:
        brand = Brand(
            name=name.strip(),
            place=place,
            size=size,
            opacity=opacity,
            logo_name=logo.filename if logo else None,
        )
        picture = await save(logo, IMAGE_EXTENSIONS) if logo else None
        try:
            content = picture.read_bytes() if picture else None
            await run_in_threadpool(brands.write, brand, content)
        finally:
            if picture:
                picture.unlink(missing_ok=True)
        return brand

    @router.get("/brand/logo", response_class=FileResponse)
    def download_logo() -> FileResponse:
        brand = brands.read()
        logo = brands.logo_path(brand) if brand else None
        if brand is None or logo is None or not logo.is_file():
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Логотип не загружен")
        return FileResponse(logo, filename=brand.logo_name)

    @router.get("/jobs/{job_id}/music", response_class=FileResponse)
    def download_music(job_id: str) -> FileResponse:
        job = find_job(job_id)
        if not job.music_name or not music_path(job).is_file():
            raise HTTPException(status.HTTP_404_NOT_FOUND, "У этого ролика нет музыки")
        return FileResponse(music_path(job), filename=job.music_name)

    @router.post("/voiceovers", status_code=status.HTTP_202_ACCEPTED)
    async def create_voiceover(
        image: Annotated[UploadFile, File()],
        text: Annotated[str, Form()] = "",
        voice: Annotated[Voice, Form()] = DEFAULT_VOICE,
        sound: Annotated[UploadFile | None, File()] = None,
        captions: Annotated[bool, Form()] = False,
        background_start: Annotated[float | None, Form()] = None,
        background_end: Annotated[float | None, Form()] = None,
        music: Annotated[UploadFile | None, File()] = None,
        music_volume: MusicVolume = DEFAULT_MUSIC_VOLUME,
        music_start: Annotated[float, Form()] = 0,
        music_end: Annotated[float | None, Form()] = None,
    ) -> Job:
        script = "" if sound else text.strip()
        if not sound and not script:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Добавь текст для озвучки")
        if background_end is not None:
            problem = clip_range_error(background_start or 0, background_end)
            if problem:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
        background = await save(image, IMAGE_EXTENSIONS | VIDEO_EXTENSIONS)
        try:
            speech = await save(sound) if sound else None
        except HTTPException:
            background.unlink(missing_ok=True)
            raise
        track = await save_music(music, music_start, music_end, background, speech)
        job = store.create(
            "auto" if speech else "en",
            kind="voiceover",
            text=script,
            voice=None if speech else voice,
            music_volume=music_volume if track else None,
            captions=captions,
            clip_start=background_start,
            clip_end=background_end,
        )
        worker.submit(job.id, background, speech, track)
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

    @router.get("/jobs/{job_id}/tracks/{track}", response_class=FileResponse)
    def download_track(job_id: str, track: Track) -> FileResponse:
        job = find_job(job_id)
        if job.kind != "split":
            raise HTTPException(status.HTTP_404_NOT_FOUND, "У этой задачи нет дорожек")
        sound = worker.track_path(job, track)
        if job.status != "done" or not sound.exists():
            raise HTTPException(status.HTTP_409_CONFLICT, "Звук еще не готов")
        return FileResponse(
            sound, media_type="audio/mp4", filename=output_filename(job, f"-{track}.m4a")
        )

    @router.get("/analytics")
    def site_stats() -> SiteStats | None:
        try:
            return analytics.stats() if analytics else None
        except AnalyticsError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc

    @router.get("/instagram")
    def instagram_account() -> InstagramAccount | None:
        try:
            return publishing.account() if publishing else None
        except InstagramError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc

    @router.get("/instagram/posts")
    def instagram_posts() -> list[InstagramPost]:
        try:
            return publishing.posts() if publishing else []
        except InstagramError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc

    @router.post("/jobs/{job_id}/publish", status_code=status.HTTP_202_ACCEPTED)
    def publish(
        job_id: str,
        target: Annotated[PublishTarget, Form()],
        caption: Annotated[str, Form(max_length=MAX_CAPTION_LENGTH)] = "",
    ) -> Job:
        source = find_job(job_id)
        if publishing is None:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "Instagram не подключен на сервере"
            )
        if source.kind not in PUBLISHABLE_KINDS:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Опубликовать можно только готовый ролик"
            )
        video = worker.output_path(source)
        if source.status != "done" or not video.exists():
            raise HTTPException(status.HTTP_409_CONFLICT, "Ролик еще не готов")
        if problem := video_error(video, target):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
        job = publishing.submit(video, target, caption.strip())
        if job is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Другой ролик уже публикуется, подожди немного"
            )
        return job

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
