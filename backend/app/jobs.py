import json
import logging
import queue
import threading
import uuid
import wave
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import NamedTuple, Protocol, cast, get_args

from app.audio import AudioExtractionError, extract_audio
from app.cleanup import (
    BEST_MARGIN_SECONDS,
    BEST_SCAN_FPS,
    SCAN_FPS,
    CleanupError,
    TextDetector,
    probe_duration,
    remove_regions,
    scan_video,
    widened,
)
from app.diarization import Diarizer, assign_speakers
from app.dubbing import Line, dub, narrate
from app.editor import Drafts, Speech
from app.erase import erase_video
from app.framing import (
    NO_FACE_MODEL_MESSAGE,
    FaceDetector,
    Shot,
    fit_picture,
    look,
    picture,
    under_bar,
)
from app.inpaint import Inpainter, probe_video
from app.listening import Heard, gaps, heard
from app.reels import (
    CROSSFADE_SECONDS,
    HEIGHT,
    Layer,
    Music,
    Overlay,
    RenderError,
    build_captions,
    cut_video,
    fill_picture,
    join_parts,
    layers_of,
    render_clip,
    render_part,
    render_reel,
)
from app.schemas import (
    BarStyle,
    CleanMode,
    DownloadMode,
    Frame,
    Heading,
    Job,
    JobKind,
    Language,
    OwnPlace,
    PublishTarget,
    Rect,
    Region,
    Segment,
    TargetLanguage,
    TextReader,
    Track,
    Voice,
)
from app.separation import VoiceSeparator, split_sound
from app.subtitles import to_txt
from app.transcription import (
    ProgressCallback,
    TranscribedSegment,
    Transcriber,
    Transcript,
)
from app.translation import TranslationError, Translator, translate_segments
from app.tts import Speaker, SpeechError
from app.youtube import Downloader, DownloadError, import_video

logger = logging.getLogger(__name__)

AUDIO_ERROR_MESSAGE = "Не удалось извлечь звук из файла"
SHUTDOWN_MESSAGE = "Сервер был остановлен до начала обработки"
REEL_ERROR_MESSAGE = "Не удалось собрать ролик. Проверь, что картинка открывается"
REEL_TRANSCRIBE_SHARE = 0.8
SPEECH_SHARE = 0.5
SCRIPT_SHARE = 0.4
SCAN_SHARE = 0.3
SPLIT_SHARE = 0.95
HEARD_FROM = 0.5
NO_SPEAKER_MESSAGE = "Озвучка не настроена на сервере"
NO_DOWNLOADER_MESSAGE = "Скачивание не настроено на сервере"
NO_TEXT_DETECTOR_MESSAGE = "Поиск текста не настроен на сервере"
NO_SEPARATOR_MESSAGE = "Разделение звука не настроено на сервере"
OWN_VIDEO_MISSING_MESSAGE = "Свое видео не найдено, загрузи его еще раз"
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


class Part(NamedTuple):
    video: Path
    length: float
    transcript: Transcript
    captions: list[str | None]


def shifted(segments: list[TranscribedSegment], seconds: float) -> list[TranscribedSegment]:
    return [
        segment.model_copy(
            update={
                "start": segment.start + seconds,
                "end": segment.end + seconds,
                "words": [
                    word.model_copy(
                        update={"start": word.start + seconds, "end": word.end + seconds}
                    )
                    for word in segment.words
                ],
            }
        )
        for segment in segments
    ]


def _bar(job: Job) -> tuple[int, BarStyle]:
    if job.heading is None or job.heading.place != "bar":
        return 0, "dark"
    return job.heading.band, job.heading.bar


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

    def track_path(self, job: Job, track: Track) -> Path: ...


def output_path(work_dir: Path, job: Job) -> Path:
    suffix = ".m4a" if job.download_mode == "audio" else ".mp4"
    return work_dir / f"{job.id}{suffix}"


def track_path(work_dir: Path, job: Job, track: Track) -> Path:
    return work_dir / f"{job.id}.{track}.m4a"


def brand_path(work_dir: Path, job: Job) -> Path:
    return work_dir / f"{job.id}.brand.png"


def heading_path(work_dir: Path, job: Job) -> Path:
    return work_dir / f"{job.id}.heading.png"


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
        publish_target: PublishTarget | None = None,
        source_job: str | None = None,
        script: str = "",
        music_name: str | None = None,
        music_start: float | None = None,
        music_end: float | None = None,
        branded: bool = False,
        remove_music: bool = False,
        captions: bool = False,
        frame: Frame = "fit",
        zoom: float = 1.0,
        crop: Rect | None = None,
        heading: Heading | None = None,
        own_video: str | None = None,
        own_place: OwnPlace = "end",
        crossfade: bool = True,
        own_start: float | None = None,
        own_end: float | None = None,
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
            publish_target=publish_target,
            source_job=source_job,
            script=script,
            music_name=music_name,
            music_start=music_start,
            music_end=music_end,
            branded=branded,
            remove_music=remove_music,
            captions=captions,
            frame=frame,
            zoom=zoom,
            crop=crop,
            heading=heading,
            own_video=own_video,
            own_place=own_place,
            crossfade=crossfade,
            own_start=own_start,
            own_end=own_end,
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
        separator: VoiceSeparator | None = None,
        face_detector: FaceDetector | None = None,
    ) -> None:
        self._face_detector = face_detector
        self._separator = separator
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

    def track_path(self, job: Job, track: Track) -> Path:
        return track_path(self._work_dir, job, track)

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
            if job.kind == "download" and media:
                import_video(media, self.output_path(job))
                self._store.update(job_id, status="done", progress=1.0)
                return
            if job.kind == "download":
                self._download(job)
                return
            if media is None:
                raise ValueError("Нет файла для обработки")
            if job.kind == "split":
                self._split(job, media)
                return
            if job.kind == "speech":
                self._listen(job, media, audio)
                return
            if job.kind == "scan":
                self._scan(job, media)
                return
            if job.kind == "cleanup":
                self._wipe(job, media, job.regions, self.output_path(job), 0.0, 1.0)
                self._store.update(job_id, status="done", progress=1.0)
                return
            if job.kind == "voiceover":
                self._make_voiceover(job, media, image, audio, self._music(job, music))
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

    def _split(self, job: Job, media: Path) -> None:
        if self._separator is None:
            raise ValueError(NO_SEPARATOR_MESSAGE)
        voice, music = self.track_path(job, "voice"), self.track_path(job, "music")
        try:
            split_sound(
                media,
                voice,
                music,
                self._separator,
                self._progress(job, 0.0, SPLIT_SHARE),
                self._render_ffmpeg,
            )
            if job.download_mode == "video":
                import_video(media, self.output_path(job), voice)
        except Exception:
            voice.unlink(missing_ok=True)
            music.unlink(missing_ok=True)
            raise
        self._store.update(job.id, status="done", progress=1.0)

    def _download(self, job: Job) -> None:
        if self._downloader is None or job.source_url is None or job.download_mode is None:
            raise DownloadError(NO_DOWNLOADER_MESSAGE)
        target = self.output_path(job)

        def report(progress: float) -> None:
            self._store.update(job.id, progress=min(progress, 1.0) * 0.99)

        try:
            found = self._downloader.download(job.source_url, job.download_mode, target, report)
        except DownloadError:
            for leftover in self._work_dir.glob(f"{job.id}.*"):
                leftover.unlink(missing_ok=True)
            raise
        self._store.update(
            job.id, status="done", progress=1.0, title=found.title, best_height=found.best_height
        )

    def _make_reel(self, job: Job, media: Path, image: Path, audio: Path) -> None:
        def render(subtitles: Path) -> None:
            render_reel(image, media, subtitles, self.output_path(job), self._render_ffmpeg)

        self._caption(job, audio, render)

    def _make_voiceover(
        self, job: Job, background: Path, sound: Path | None, audio: Path, music: Music | None
    ) -> None:
        if sound:
            extract_audio(sound, audio)
        elif self._speaker is None or job.voice is None:
            raise SpeechError(NO_SPEAKER_MESSAGE)
        else:
            self._speaker.speak(job.text, job.voice, audio)
        self._store.update(job.id, progress=SPEECH_SHARE)
        with wave.open(str(audio), "rb") as speech:
            duration = speech.getnframes() / speech.getframerate()

        def render(subtitles: Path | None) -> None:
            render_reel(
                background,
                audio,
                subtitles,
                self.output_path(job),
                self._render_ffmpeg,
                music,
                duration,
                (job.clip_start, job.clip_end),
            )

        if job.captions:
            self._caption(job, audio, render)
            return
        render(None)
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
        drafts = Drafts(self._work_dir, job)
        piece = self._work_dir / f"{job.id}.piece.mp4"
        voice_track = self._work_dir / f"{job.id}.voice.wav"
        subtitles = self._work_dir / f"{job.id}.ass"
        moves = self._work_dir / f"{job.id}.moves.txt"
        try:
            voice: Path | None = None
            script: Transcript | None = None
            if job.text:
                script, voice = self._read_script(job, duration, voice_track, drafts)
            cleaning = (SCRIPT_SHARE, 0.8) if script else (0.05, 0.35)
            video = self._edit_piece(job, media, piece, drafts, cleaning)
            self._store.update(job.id, progress=cleaning[1])
            framed = self._picture(job, video, drafts, moves)
            speech = self._speech_only(job, video, drafts) if job.remove_music else None
            if script:
                transcript, error = script, None
                segments = assign_speakers(script.segments, [])
            else:
                transcript, segments, error = self._hear(job, speech or video, audio, drafts)
            spoken = job.translate_to or transcript.detected_language
            if job.voice and spoken != "en":
                raise SpeechError(ENGLISH_ONLY_MESSAGE)
            texts = [seg.translation or seg.text for seg in segments] if job.voice else None
            if job.voice and texts is not None and script is None:
                lines = [
                    Line(seg.start, seg.end, text)
                    for seg, text in zip(segments, texts, strict=True)
                    if text.strip()
                ]
                voice = self._dub(job, lines, duration, voice_track, drafts)
            self._store.update(job.id, progress=0.85)
            captions = texts if texts is not None else [seg.translation for seg in segments]
            spoken_part = Part(video, duration, transcript, list(captions))
            overlay = Overlay(subtitles, music, self._layers(job))
            if job.own_video:
                self._join_own(job, spoken_part, framed, voice or speech, overlay, drafts)
            else:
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
                    voice or speech,
                    brand_path(self._work_dir, job) if job.branded else None,
                    framed,
                    self._heading(job),
                )
        finally:
            for leftover in (piece, voice_track, subtitles, moves):
                leftover.unlink(missing_ok=True)
            drafts.close()
        self._finish_captioned(job, transcript, segments, error)

    def _heading(self, job: Job) -> Layer | None:
        if job.heading is None:
            return None
        seconds = None if job.heading.place == "bar" else job.heading.seconds
        return Layer(heading_path(self._work_dir, job), seconds)

    def _layers(self, job: Job) -> list[Layer]:
        return layers_of(
            brand_path(self._work_dir, job) if job.branded else None, self._heading(job)
        )

    def _join_own(
        self,
        job: Job,
        quote: Part,
        framed: str,
        sound: Path | None,
        overlay: Overlay,
        drafts: Drafts,
    ) -> None:
        own = self._own_part(job, drafts)
        rendered = self._work_dir / f"{job.id}.quote.mp4"
        try:
            render_part(
                quote.video,
                quote.length,
                framed,
                rendered,
                self._render_ffmpeg,
                sound,
                self._work_dir,
            )
            parts = [quote._replace(video=rendered), own]
            first, second = parts if job.own_place == "end" else parts[::-1]
            fade = CROSSFADE_SECONDS if job.crossfade else 0.0
            later = first.length - fade
            segments = [*first.transcript.segments, *shifted(second.transcript.segments, later)]
            overlay.subtitles.write_text(
                build_captions(segments, [*first.captions, *second.captions]), encoding="utf-8"
            )
            join_parts(
                first.video,
                second.video,
                first.length,
                later + second.length,
                fade,
                overlay,
                self.output_path(job),
                self._render_ffmpeg,
            )
        finally:
            rendered.unlink(missing_ok=True)

    def _own_part(self, job: Job, drafts: Drafts) -> Part:
        own = self._store.get(job.own_video or "")
        if own is None:
            raise ValueError(OWN_VIDEO_MISSING_MESSAGE)
        band, style = _bar(job)
        ready = drafts.path(".mp4", "own", own.id, job.own_start, job.own_end, band, style)
        heard = ready.with_suffix(".json")
        if not (ready.is_file() and heard.is_file()):
            made = self._work_dir / f"{job.id}.own.mp4"
            sound = self._work_dir / f"{job.id}.own.wav"
            try:
                source = self.output_path(own)
                start = job.own_start or 0.0
                end = job.own_end or probe_duration(source)
                render_part(
                    source,
                    end - start,
                    under_bar(fill_picture(HEIGHT - band), band, style),
                    made,
                    self._render_ffmpeg,
                    start=start,
                )
                extract_audio(made, sound)
                transcript = self._transcriber.transcribe(
                    sound, "en", self._progress(job, 0.85, 0.9)
                )
                made.replace(ready)
                heard.write_text(transcript.model_dump_json(), encoding="utf-8")
            finally:
                made.unlink(missing_ok=True)
                sound.unlink(missing_ok=True)
        transcript = Transcript.model_validate_json(heard.read_text(encoding="utf-8"))
        return Part(ready, probe_duration(ready), transcript, [None] * len(transcript.segments))

    def _edit_piece(
        self, job: Job, media: Path, piece: Path, drafts: Drafts, share: tuple[float, float]
    ) -> Path:
        start, end = job.clip_start or 0.0, job.clip_end or 0.0
        url = self._sharper_source(job, media)
        mark = ["sharp"] if url else []
        ready = drafts.path(".mp4", "clean", start, end, job.clean_mode, job.text_reader, *mark)
        if job.clean and ready.is_file():
            return ready
        sharp = self._sharp_piece(job, url, drafts) if url else None
        if sharp:
            piece = sharp
        else:
            cut_video(media, start, end - start, piece, self._render_ffmpeg)
        if not job.clean:
            return piece
        cleaned = self._work_dir / f"{job.id}.clean.mp4"
        try:
            return self._clean(job, piece, cleaned, *share).replace(ready)
        finally:
            cleaned.unlink(missing_ok=True)

    def _listen(self, job: Job, media: Path, audio: Path) -> None:
        ready = Drafts(self._work_dir, job).path(".json", "heard")
        known = Heard.model_validate_json(ready.read_text("utf-8")) if ready.is_file() else Heard()
        missing = gaps(known.spans, job.clip_start or 0.0, job.clip_end or 0.0)
        for index, (left, right) in enumerate(missing):
            extract_audio(media, audio, start=left, duration=right - left)
            language = known.language if known.language in get_args(Language) else "auto"
            transcript = self._transcriber.transcribe(
                audio,
                cast(Language, language),
                self._progress(job, index / len(missing), (index + 1) / len(missing)),
            )
            words = [
                word.model_copy(update={"start": word.start + left, "end": word.end + left})
                for segment in transcript.segments
                for word in segment.words
            ]
            known = heard(known, (left, right), words, transcript.detected_language)
            ready.write_text(known.model_dump_json(), encoding="utf-8")
        self._store.update(
            job.id,
            status="done",
            progress=1.0,
            words=known.words,
            heard=known.spans,
            detected_language=known.language,
        )

    def _sharper_source(self, job: Job, media: Path) -> str | None:
        if job.frame == "fit" or self._downloader is None or job.source_job is None:
            return None
        source = self._store.get(job.source_job)
        if source is None or source.source_url is None or source.best_height is None:
            return None
        _, height, _, _ = probe_video(media)
        return source.source_url if source.best_height > height else None

    def _sharp_piece(self, job: Job, url: str, drafts: Drafts) -> Path | None:
        start, end = job.clip_start or 0.0, job.clip_end or 0.0
        ready = drafts.path(".mp4", "sharp", start, end)
        if ready.is_file():
            return ready
        loading = self._work_dir / f"{job.id}.sharp.mp4"
        try:
            if self._downloader:
                self._downloader.download_piece(url, start, end, loading)
                return loading.replace(ready)
        except DownloadError as exc:
            logger.warning("job %s: sharp piece failed, using the source: %s", job.id, exc)
        finally:
            loading.unlink(missing_ok=True)
        return None

    def _picture(self, job: Job, video: Path, drafts: Drafts, moves: Path) -> str:
        band, style = _bar(job)
        area = HEIGHT - band
        if job.frame == "fit":
            return under_bar(fit_picture(job.zoom, area), band, style)
        faces = job.frame == "face"
        if faces and self._face_detector is None:
            raise CleanupError(NO_FACE_MODEL_MESSAGE)
        shot = self._shot(job, video, drafts, faces)
        return under_bar(picture(shot, job.frame, job.zoom, job.crop, moves, area), band, style)

    def _shot(self, job: Job, video: Path, drafts: Drafts, faces: bool) -> Shot:
        width, height, _, _ = probe_video(video)
        key = ("shot", job.clip_start, job.clip_end, width, height)
        with_faces = drafts.path(".json", *key, True)
        known = [with_faces] if faces else [with_faces, drafts.path(".json", *key, False)]
        for ready in known:
            if ready.is_file():
                return Shot.model_validate_json(ready.read_text(encoding="utf-8"))
        detector = self._face_detector if faces else None
        shot = look(video, self._work_dir / f"{job.id}-faces", self._render_ffmpeg, detector)
        known[-1].write_text(shot.model_dump_json(), encoding="utf-8")
        return shot

    def _speech_only(self, job: Job, video: Path, drafts: Drafts) -> Path:
        if self._separator is None:
            raise ValueError(NO_SEPARATOR_MESSAGE)
        ready = drafts.path(".wav", "no-music", job.clip_start, job.clip_end)
        if not ready.is_file():
            track = self._work_dir / f"{job.id}.speech.wav"
            progress = self._progress(job, 0.35, HEARD_FROM)
            try:
                split_sound(video, track, None, self._separator, progress, self._render_ffmpeg)
                track.replace(ready)
            finally:
                track.unlink(missing_ok=True)
        return ready

    def _hear(
        self, job: Job, video: Path, audio: Path, drafts: Drafts
    ) -> tuple[Transcript, list[Segment], str | None]:
        mark = ["no-music"] if job.remove_music else []
        ready = drafts.path(
            ".json", "speech", job.clip_start, job.clip_end, job.translate_to, *mark
        )
        if ready.is_file():
            speech = Speech.model_validate_json(ready.read_text(encoding="utf-8"))
            return speech.transcript, speech.segments, None
        extract_audio(video, audio)
        transcript, segments, error = self._transcribe(
            job, audio, HEARD_FROM if job.remove_music else 0.35, 0.65
        )
        if error is None:
            speech = Speech(transcript=transcript, segments=segments)
            ready.write_text(speech.model_dump_json(), encoding="utf-8")
        return transcript, segments, error

    def _dub(
        self, job: Job, lines: list[Line], duration: float, voice_track: Path, drafts: Drafts
    ) -> Path:
        if self._speaker is None or job.voice is None:
            raise SpeechError(NO_SPEAKER_MESSAGE)
        ready = drafts.path(".wav", "dub", job.voice, duration, json.dumps(lines))
        if not ready.is_file():
            dub(
                lines,
                duration,
                self._speaker,
                job.voice,
                voice_track,
                self._render_ffmpeg,
                self._progress(job, 0.65, 0.85),
            )
            voice_track.replace(ready)
        return ready

    def _read_script(
        self, job: Job, duration: float, voice_track: Path, drafts: Drafts
    ) -> tuple[Transcript, Path]:
        if self._speaker is None or job.voice is None:
            raise SpeechError(NO_SPEAKER_MESSAGE)
        ready = drafts.path(".wav", "script", job.voice, duration, job.text)
        spoken = ready.with_suffix(".json")
        if spoken.is_file():
            return Transcript.model_validate_json(spoken.read_text(encoding="utf-8")), ready
        lines = narrate(
            job.text,
            duration,
            self._speaker,
            job.voice,
            voice_track,
            self._render_ffmpeg,
            self._progress(job, 0, SCRIPT_SHARE),
        )
        transcript = Transcript(
            detected_language="en",
            segments=[TranscribedSegment(**line._asdict(), words=[]) for line in lines],
        )
        voice_track.replace(ready)
        spoken.write_text(transcript.model_dump_json(), encoding="utf-8")
        return transcript, ready

    def _clean(self, job: Job, piece: Path, cleaned: Path, start: float, end: float) -> Path:
        scanned = start + (end - start) * SCAN_SHARE
        regions = scan_video(
            piece,
            self._work_dir / f"{job.id}-frames",
            self._text_detector(job),
            self._progress(job, start, scanned),
            self._render_ffmpeg,
            self._scan_fps(job),
        )
        if not regions:
            return piece
        self._wipe(job, piece, regions, cleaned, scanned, end)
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
        erase_video(video, regions, target, self._inpainter, progress, self._render_ffmpeg)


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

    def track_path(self, job: Job, track: Track) -> Path:
        return self._runner.track_path(job, track)

    def _loop(self) -> None:
        while (item := self._queue.get()) is not None:
            if self._stopping.is_set():
                self._runner.discard(*item)
            else:
                self._runner.run(*item)
