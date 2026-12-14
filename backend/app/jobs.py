import logging
import queue
import threading
import uuid
import wave
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Protocol

from app.audio import AudioExtractionError, extract_audio
from app.cleanup import (
    BEST_MARGIN_SECONDS,
    BEST_SCAN_FPS,
    SCAN_FPS,
    CleanupError,
    TextDetector,
    remove_regions,
    scan_video,
    widened,
)
from app.diarization import Diarizer, assign_speakers
from app.dubbing import Line, dub
from app.inpaint import Inpainter, inpaint_video
from app.reels import Music, RenderError, build_captions, cut_video, render_clip, render_reel
from app.schemas import (
    CleanMode,
    DownloadMode,
    Job,
    JobKind,
    Language,
    Region,
    Segment,
    TargetLanguage,
    TextReader,
    Voice,
)
from app.subtitles import to_txt
from app.transcription import ProgressCallback, Transcriber, Transcript
from app.translation import TranslationError, Translator, translate_segments
from app.tts import Speaker, SpeechError
from app.youtube import Downloader, DownloadError

logger = logging.getLogger(__name__)

AUDIO_ERROR_MESSAGE = "Не удалось извлечь звук из файла"
SHUTDOWN_MESSAGE = "Сервер был остановлен до начала обработки"
REEL_ERROR_MESSAGE = "Не удалось собрать ролик. Проверь, что картинка открывается"
REEL_TRANSCRIBE_SHARE = 0.8
SPEECH_SHARE = 0.5
NO_SPEAKER_MESSAGE = "Озвучка не настроена на сервере"
NO_DOWNLOADER_MESSAGE = "Скачивание не настроено на сервере"
NO_TEXT_DETECTOR_MESSAGE = "Поиск текста не настроен на сервере"
NO_INPAINTER_MESSAGE = "Дорисовка фона не настроена на сервере"
ENGLISH_ONLY_MESSAGE = (
    "Голоса пока говорят только по-английски. Выбери английские субтитры "
    "или видео с английской речью"
)
TRANSCRIBE_WEIGHT = 1.0
DIARIZE_WEIGHT = 0.15
TRANSLATE_WEIGHT = 0.6

QueueItem = tuple[str, Path | None, Path | None, Path | None]

TRANSLATION_ERROR_PREFIX = "Перевод не выполнен: "
PROGRESS_STEP = 0.01


def _stage_ends(diarize: bool, translate: bool) -> tuple[float, float]:
    transcribe = TRANSCRIBE_WEIGHT
    diarize_weight = DIARIZE_WEIGHT if diarize else 0.0
    total = transcribe + diarize_weight + (TRANSLATE_WEIGHT if translate else 0.0)
    return transcribe / total, (transcribe + diarize_weight) / total


class JobTable(Protocol):
    def __getitem__(self, key: str, /) -> Job: ...
    def __setitem__(self, key: str, value: Job, /) -> None: ...
    def get(self, key: str, /) -> Job | None: ...


class JobQueue(Protocol):
    def submit(
        self,
        job_id: str,
        media: Path | None = None,
        image: Path | None = None,
        music: Path | None = None,
    ) -> None: ...

    def output_path(self, job: Job) -> Path: ...


def output_path(work_dir: Path, job: Job) -> Path:
    suffix = ".m4a" if job.download_mode == "audio" else ".mp4"
    return work_dir / f"{job.id}{suffix}"


class JobStore:
    def __init__(self, table: JobTable | None = None) -> None:
        self._jobs: JobTable = {} if table is None else table
        self._latest: dict[str, Job] = {}
        self._written: dict[str, Job] = {}
        self._lock = threading.Lock()

    def create(
        self,
        language: Language,
        diarize: bool = False,
        translate_to: TargetLanguage | None = None,
        kind: JobKind = "transcript",
        clip_start: float | None = None,
        clip_end: float | None = None,
        text: str = "",
        voice: Voice | None = None,
        music_volume: float | None = None,
        source_url: str | None = None,
        download_mode: DownloadMode | None = None,
        regions: list[Region] | None = None,
        clean: bool = False,
        clean_mode: CleanMode = "quality",
        text_reader: TextReader = "vision",
    ) -> Job:
        job = Job(
            id=uuid.uuid4().hex,
            kind=kind,
            status="queued",
            progress=0,
            language=language,
            diarize=diarize,
            translate_to=translate_to,
            detected_language=None,
            text=text,
            segments=[],
            error=None,
            clip_start=clip_start,
            clip_end=clip_end,
            voice=voice,
            music_volume=music_volume,
            source_url=source_url,
            download_mode=download_mode,
            regions=regions or [],
            clean=clean,
            clean_mode=clean_mode,
            text_reader=text_reader,
        )
        with self._lock:
            self._jobs[job.id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def update(self, job_id: str, **changes: object) -> Job:
        with self._lock:
            current = self._latest.get(job_id) or self._jobs[job_id]
            job = current.model_copy(update=changes)
            self._latest[job_id] = job
            written = self._written.get(job_id, current)
            small_step = abs(job.progress - written.progress) < PROGRESS_STEP
            if set(changes) == {"progress"} and small_step:
                return job
            self._jobs[job_id] = job
            self._written[job_id] = job
            return job


class JobRunner:
    def __init__(
        self,
        store: JobStore,
        transcriber: Transcriber,
        work_dir: Path,
        diarizer: Diarizer | None = None,
        translator: Translator | None = None,
        render_ffmpeg: str = "ffmpeg",
        speaker: Speaker | None = None,
        downloader: Downloader | None = None,
        text_detectors: Mapping[TextReader, TextDetector] | None = None,
        inpainter: Inpainter | None = None,
    ) -> None:
        self._inpainter = inpainter
        self._text_detectors = dict(text_detectors or {})
        self._speaker = speaker
        self._downloader = downloader
        self._store = store
        self._render_ffmpeg = render_ffmpeg
        self._transcriber = transcriber
        self._diarizer = diarizer
        self._translator = translator
        self._work_dir = work_dir

    def output_path(self, job: Job) -> Path:
        return output_path(self._work_dir, job)

    def discard(
        self, job_id: str, media: Path | None, image: Path | None, music: Path | None
    ) -> None:
        for path in (media, image, music):
            if path:
                path.unlink(missing_ok=True)
        self._store.update(job_id, status="failed", error=SHUTDOWN_MESSAGE)

    def run(self, job_id: str, media: Path | None, image: Path | None, music: Path | None) -> None:
        audio = self._work_dir / f"{job_id}.wav"
        try:
            job = self._store.update(job_id, status="processing")
            if job.kind == "download":
                self._download(job)
                return
            if media is None:
                raise ValueError("Нет файла для обработки")
            if job.kind == "scan":
                self._scan(job, media)
                return
            if job.kind == "cleanup":
                self._wipe(job, media, job.regions, self.output_path(job), 0.0, 1.0)
                self._store.update(job_id, status="done", progress=1.0)
                return
            if job.kind == "voiceover":
                self._make_voiceover(job, media, audio, self._music(job, music))
                return
            if job.kind == "edit" and job.clip_start is not None and job.clip_end is not None:
                self._make_edit(job, media, audio, self._music(job, music))
                return
            if job.kind == "clip" and job.clip_start is not None and job.clip_end is not None:
                self._make_clip(
                    job, media, audio, job.clip_start, job.clip_end, self._music(job, music)
                )
                return
            extract_audio(media, audio)
            if job.kind == "reel" and image:
                self._make_reel(job, media, image, audio)
                return
            diarizer = self._diarizer if job.diarize else None
            translator = self._translator if job.translate_to else None
            transcribed_until, diarized_until = _stage_ends(
                diarizer is not None, translator is not None
            )

            def report(start: float, end: float) -> ProgressCallback:
                def update(progress: float) -> None:
                    self._store.update(job_id, progress=start + progress * (end - start))

                return update

            transcript = self._transcriber.transcribe(
                audio, job.language, report(0, transcribed_until)
            )
            turns = diarizer.diarize(audio) if diarizer else []
            segments = assign_speakers(transcript.segments, turns)
            self._store.update(job_id, progress=diarized_until)
            error = None
            if translator and job.translate_to:
                try:
                    segments = translate_segments(
                        segments,
                        transcript.detected_language,
                        job.translate_to,
                        translator,
                        report(diarized_until, 1.0),
                    )
                except TranslationError as exc:
                    logger.warning("job %s: translation failed: %s", job_id, exc)
                    error = f"{TRANSLATION_ERROR_PREFIX}{exc}"
            self._store.update(
                job_id,
                status="done",
                progress=1.0,
                diarize=diarizer is not None,
                detected_language=transcript.detected_language,
                segments=segments,
                text=to_txt(segments).strip(),
                error=error,
            )
        except CleanupError as exc:
            logger.warning("job %s: cleanup failed: %s", job_id, exc)
            self._store.update(job_id, status="failed", error=str(exc))
        except DownloadError as exc:
            logger.warning("job %s: download failed: %s", job_id, exc)
            self._store.update(job_id, status="failed", error=str(exc))
        except SpeechError as exc:
            logger.warning("job %s: speech failed: %s", job_id, exc)
            self._store.update(job_id, status="failed", error=str(exc))
        except RenderError as exc:
            logger.warning("job %s: reel rendering failed: %s", job_id, exc)
            self._store.update(job_id, status="failed", error=REEL_ERROR_MESSAGE)
        except AudioExtractionError as exc:
            logger.warning("job %s: audio extraction failed: %s", job_id, exc)
            self._store.update(job_id, status="failed", error=AUDIO_ERROR_MESSAGE)
        except Exception as exc:
            logger.exception("job %s failed", job_id)
            self._store.update(job_id, status="failed", error=str(exc))
        finally:
            audio.unlink(missing_ok=True)
            for extra in (media, image, music):
                if extra:
                    extra.unlink(missing_ok=True)

    @staticmethod
    def _music(job: Job, music: Path | None) -> Music | None:
        return Music(music, job.music_volume) if music and job.music_volume is not None else None

    def _text_detector(self, job: Job) -> TextDetector:
        detector = self._text_detectors.get(job.text_reader)
        if detector is None:
            raise CleanupError(NO_TEXT_DETECTOR_MESSAGE)
        return detector

    def _scan(self, job: Job, media: Path) -> None:
        detector = self._text_detector(job)
        kept = media.rename(self.output_path(job))

        def report(progress: float) -> None:
            self._store.update(job.id, progress=min(progress, 0.99))

        try:
            regions = scan_video(
                kept,
                self._work_dir / f"{job.id}-frames",
                detector,
                report,
                self._render_ffmpeg,
                self._scan_fps(job),
            )
        except CleanupError:
            kept.unlink(missing_ok=True)
            raise
        self._store.update(job.id, status="done", progress=1.0, regions=regions)

    def _download(self, job: Job) -> None:
        if self._downloader is None or job.source_url is None or job.download_mode is None:
            raise DownloadError(NO_DOWNLOADER_MESSAGE)
        target = self.output_path(job)

        def report(progress: float) -> None:
            self._store.update(job.id, progress=min(progress, 1.0) * 0.99)

        try:
            title = self._downloader.download(job.source_url, job.download_mode, target, report)
        except DownloadError:
            for leftover in self._work_dir.glob(f"{job.id}.*"):
                leftover.unlink(missing_ok=True)
            raise
        self._store.update(job.id, status="done", progress=1.0, title=title)

    def _make_reel(self, job: Job, media: Path, image: Path, audio: Path) -> None:
        def render(subtitles: Path) -> None:
            render_reel(image, media, subtitles, self.output_path(job), self._render_ffmpeg)

        self._caption(job, audio, render)

    def _make_voiceover(self, job: Job, picture: Path, audio: Path, music: Music | None) -> None:
        if self._speaker is None or job.voice is None:
            raise SpeechError(NO_SPEAKER_MESSAGE)
        self._speaker.speak(job.text, job.voice, audio)
        self._store.update(job.id, progress=SPEECH_SHARE)
        with wave.open(str(audio), "rb") as speech:
            duration = speech.getnframes() / speech.getframerate()
        render_reel(
            picture, audio, None, self.output_path(job), self._render_ffmpeg, music, duration
        )
        self._store.update(job.id, status="done", progress=1.0)

    def _make_clip(
        self, job: Job, media: Path, audio: Path, start: float, end: float, music: Music | None
    ) -> None:
        extract_audio(media, audio, start=start, duration=end - start)

        def render(subtitles: Path) -> None:
            render_clip(
                media,
                start,
                end - start,
                subtitles,
                self.output_path(job),
                self._render_ffmpeg,
                music,
            )

        self._caption(job, audio, render)

    def _progress(self, job: Job, start: float, end: float) -> ProgressCallback:
        def update(progress: float) -> None:
            self._store.update(job.id, progress=start + progress * (end - start))

        return update

    def _transcribe(
        self, job: Job, audio: Path, start: float, end: float
    ) -> tuple[Transcript, list[Segment], str | None]:
        translator = self._translator if job.translate_to else None
        transcribed_until = start + (end - start) * (0.5 if translator else 1.0)
        transcript = self._transcriber.transcribe(
            audio, job.language, self._progress(job, start, transcribed_until)
        )
        segments = assign_speakers(transcript.segments, [])
        error = None
        if translator and job.translate_to:
            try:
                segments = translate_segments(
                    segments,
                    transcript.detected_language,
                    job.translate_to,
                    translator,
                    self._progress(job, transcribed_until, end),
                )
            except TranslationError as exc:
                logger.warning("job %s: translation failed: %s", job.id, exc)
                error = f"{TRANSLATION_ERROR_PREFIX}{exc}"
        return transcript, segments, error

    def _finish_captioned(
        self, job: Job, transcript: Transcript, segments: list[Segment], error: str | None
    ) -> None:
        self._store.update(
            job.id,
            status="done",
            progress=1.0,
            detected_language=transcript.detected_language,
            segments=segments,
            text=to_txt(segments).strip(),
            error=error,
        )

    def _caption(self, job: Job, audio: Path, render: Callable[[Path], None]) -> None:
        transcript, segments, error = self._transcribe(job, audio, 0, REEL_TRANSCRIBE_SHARE)
        subtitles = self._work_dir / f"{job.id}.ass"
        try:
            subtitles.write_text(
                build_captions(transcript.segments, [seg.translation for seg in segments]),
                encoding="utf-8",
            )
            render(subtitles)
        finally:
            subtitles.unlink(missing_ok=True)
        self._finish_captioned(job, transcript, segments, error)

    def _make_edit(self, job: Job, media: Path, audio: Path, music: Music | None) -> None:
        start, end = job.clip_start or 0.0, job.clip_end or 0.0
        duration = end - start
        piece = self._work_dir / f"{job.id}.piece.mp4"
        cleaned = self._work_dir / f"{job.id}.clean.mp4"
        voice_track = self._work_dir / f"{job.id}.voice.wav"
        subtitles = self._work_dir / f"{job.id}.ass"
        try:
            cut_video(media, start, duration, piece, self._render_ffmpeg)
            video = self._clean(job, piece, cleaned) if job.clean else piece
            self._store.update(job.id, progress=0.35)
            extract_audio(video, audio)
            transcript, segments, error = self._transcribe(job, audio, 0.35, 0.65)
            spoken = job.translate_to or transcript.detected_language
            if job.voice and spoken != "en":
                raise SpeechError(ENGLISH_ONLY_MESSAGE)
            texts = [seg.translation or seg.text for seg in segments] if job.voice else None
            if job.voice and texts is not None:
                if self._speaker is None:
                    raise SpeechError(NO_SPEAKER_MESSAGE)
                lines = [
                    Line(seg.start, seg.end, text)
                    for seg, text in zip(segments, texts, strict=True)
                    if text.strip()
                ]
                dub(lines, duration, self._speaker, job.voice, voice_track, self._render_ffmpeg)
            self._store.update(job.id, progress=0.85)
            captions = texts if texts is not None else [seg.translation for seg in segments]
            subtitles.write_text(
                build_captions(transcript.segments, list(captions)), encoding="utf-8"
            )
            render_clip(
                video,
                0,
                duration,
                subtitles,
                self.output_path(job),
                self._render_ffmpeg,
                music,
                voice_track if job.voice else None,
            )
        finally:
            for leftover in (piece, cleaned, voice_track, subtitles):
                leftover.unlink(missing_ok=True)
        self._finish_captioned(job, transcript, segments, error)

    def _clean(self, job: Job, piece: Path, cleaned: Path) -> Path:
        regions = scan_video(
            piece,
            self._work_dir / f"{job.id}-frames",
            self._text_detector(job),
            self._progress(job, 0.05, 0.3),
            self._render_ffmpeg,
            self._scan_fps(job),
        )
        if not regions:
            return piece
        self._wipe(job, piece, regions, cleaned, 0.3, 0.35)
        return cleaned

    @staticmethod
    def _scan_fps(job: Job) -> int:
        return BEST_SCAN_FPS if job.clean_mode == "best" else SCAN_FPS

    def _wipe(
        self, job: Job, video: Path, regions: list[Region], target: Path, start: float, end: float
    ) -> None:
        if job.clean_mode == "best":
            regions = widened(regions, BEST_MARGIN_SECONDS)
        if job.clean_mode == "fast":
            remove_regions(video, regions, target, self._render_ffmpeg)
            return
        if self._inpainter is None:
            raise CleanupError(NO_INPAINTER_MESSAGE)
        progress = self._progress(job, start, end)
        inpaint_video(video, regions, target, self._inpainter, progress, self._render_ffmpeg)


class JobWorker:
    def __init__(self, runner: JobRunner) -> None:
        self._runner = runner
        self._queue: queue.Queue[QueueItem | None] = queue.Queue()
        self._stopping = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="job-worker", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stopping.set()
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if item is not None:
                self._runner.discard(*item)
        self._queue.put(None)
        self._thread.join(timeout)

    def submit(
        self,
        job_id: str,
        media: Path | None = None,
        image: Path | None = None,
        music: Path | None = None,
    ) -> None:
        self._queue.put((job_id, media, image, music))

    def output_path(self, job: Job) -> Path:
        return self._runner.output_path(job)

    def _loop(self) -> None:
        while (item := self._queue.get()) is not None:
            if self._stopping.is_set():
                self._runner.discard(*item)
            else:
                self._runner.run(*item)
