import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from app.cleanup import probe_duration
from app.diarization import SpeakerTurn
from app.jobs import (
    ENGLISH_ONLY_MESSAGE,
    NO_DOWNLOADER_MESSAGE,
    NO_TEXT_DETECTOR_MESSAGE,
    REEL_ERROR_MESSAGE,
    JobRunner,
    JobStore,
    JobWorker,
)
from app.schemas import DownloadMode, Job, Language, Region, Segment, TargetLanguage
from app.translation import TranslationError
from app.tts import SpeechError
from app.youtube import DownloadError
from tests.conftest import (
    RENDER_FFMPEG,
    FakeDiarizer,
    FakeDownloader,
    FakeSpeaker,
    FakeTextDetector,
    FakeTranscriber,
    FakeTranslator,
    GrayInpainter,
    MakeMedia,
    requires_libass,
)

YOUTUBE_URL = "https://youtu.be/jNQXAC9IVRw"


def make_worker(*args: Any, **kwargs: Any) -> JobWorker:
    return JobWorker(JobRunner(*args, **kwargs))


class CountingTable(dict[str, Job]):
    writes = 0

    def __setitem__(self, key: str, value: Job) -> None:
        self.writes += 1
        super().__setitem__(key, value)


def test_store_keeps_jobs_in_given_table() -> None:
    table: dict[str, Job] = {}
    store = JobStore(table)
    job = store.create("en")
    assert table[job.id] == job
    store.update(job.id, status="processing")
    assert table[job.id].status == "processing"


def test_store_skips_tiny_progress_writes() -> None:
    table = CountingTable()
    store = JobStore(table)
    job = store.create("en")
    writes = table.writes
    for step in range(1, 100):
        assert store.update(job.id, progress=step / 1000).progress == step / 1000
    assert table.writes - writes <= 10
    store.update(job.id, status="done", progress=1.0)
    assert table[job.id].status == "done"


def wait_finished(store: JobStore, job_ids: list[str]) -> list[Job]:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        jobs = [job for job_id in job_ids if (job := store.get(job_id))]
        if all(job.status in ("done", "failed") for job in jobs):
            return jobs
        time.sleep(0.01)
    raise AssertionError("jobs did not finish")


def run_one(
    transcriber: FakeTranscriber,
    media: Path,
    work_dir: Path,
    language: Language = "auto",
    diarizer: FakeDiarizer | None = None,
    diarize: bool = False,
    translator: FakeTranslator | None = None,
    translate_to: TargetLanguage | None = None,
) -> Job:
    store = JobStore()
    job = store.create(language, diarize=diarize, translate_to=translate_to)
    worker = make_worker(store, transcriber, work_dir, diarizer=diarizer, translator=translator)
    worker.start()
    worker.submit(job.id, media)
    [result] = wait_finished(store, [job.id])
    worker.stop()
    return result


def test_store_creates_queued_job() -> None:
    job = JobStore().create("hy")
    assert job.status == "queued"
    assert job.language == "hy"
    assert job.progress == 0
    assert job.segments == []


DIALOGUE = [Segment(start=0, end=1, text="Привет"), Segment(start=1, end=2, text="Ողջույն")]
TURNS = [
    SpeakerTurn(start=0, end=1, speaker="SPEAKER_00"),
    SpeakerTurn(start=1, end=2, speaker="SPEAKER_01"),
]


def test_worker_labels_speakers_when_requested(make_media: MakeMedia, tmp_path: Path) -> None:
    diarizer = FakeDiarizer(TURNS)
    job = run_one(
        FakeTranscriber(DIALOGUE), make_media("v.mp4"), tmp_path, diarizer=diarizer, diarize=True
    )
    assert job.status == "done"
    assert job.diarize is True
    assert [s.speaker for s in job.segments] == [1, 2]
    assert job.text == "Спикер 1: Привет\nСпикер 2: Ողջույն"


def test_worker_skips_diarization_when_not_requested(make_media: MakeMedia, tmp_path: Path) -> None:
    diarizer = FakeDiarizer(TURNS)
    job = run_one(FakeTranscriber(DIALOGUE), make_media("v.mp4"), tmp_path, diarizer=diarizer)
    assert diarizer.calls == 0
    assert [s.speaker for s in job.segments] == [None, None]


def test_worker_without_diarizer_ignores_request(make_media: MakeMedia, tmp_path: Path) -> None:
    job = run_one(FakeTranscriber(DIALOGUE), make_media("v.mp4"), tmp_path, diarize=True)
    assert job.status == "done"
    assert job.diarize is False
    assert [s.speaker for s in job.segments] == [None, None]


def test_store_returns_none_for_unknown_id() -> None:
    assert JobStore().get("missing") is None


def test_worker_completes_job(make_media: MakeMedia, tmp_path: Path) -> None:
    transcriber = FakeTranscriber([Segment(start=0, end=1, text="hi")], detected="hy")
    job = run_one(transcriber, make_media("v.mp4"), tmp_path, "hy")
    assert job.status == "done"
    assert job.text == "hi"
    assert job.progress == 1.0
    assert job.detected_language == "hy"
    assert job.segments == [Segment(start=0, end=1, text="hi")]
    assert transcriber.calls == ["hy"]


def test_worker_removes_media_and_audio(make_media: MakeMedia, tmp_path: Path) -> None:
    media = tmp_path / "in.mp4"
    make_media("v.mp4").rename(media)
    run_one(FakeTranscriber([]), media, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_worker_fails_on_bad_media(tmp_path: Path) -> None:
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"junk")
    job = run_one(FakeTranscriber([]), bad, tmp_path, "ru")
    assert job.status == "failed"
    assert job.error == "Не удалось извлечь звук из файла"
    assert list(tmp_path.iterdir()) == []


def test_worker_fails_on_transcriber_error(make_media: MakeMedia, tmp_path: Path) -> None:
    media = tmp_path / "in.mp4"
    make_media("v.mp4").rename(media)
    job = run_one(FakeTranscriber([], error=RuntimeError("model crashed")), media, tmp_path)
    assert job.status == "failed"
    assert job.error == "model crashed"
    assert list(tmp_path.iterdir()) == []


def test_stop_does_not_wait_for_queued_jobs(make_media: MakeMedia, tmp_path: Path) -> None:
    gate = threading.Event()
    store = JobStore()
    worker = make_worker(store, FakeTranscriber([], gate=gate), tmp_path)
    jobs = [store.create("ru") for _ in range(3)]
    media = [make_media(f"{job.id}.mp4") for job in jobs]
    worker.start()
    for job, path in zip(jobs, media, strict=True):
        worker.submit(job.id, path)
    while (first := store.get(jobs[0].id)) is None or first.status != "processing":
        time.sleep(0.01)
    started = time.monotonic()
    worker.stop(timeout=0.5)
    gate.set()
    assert time.monotonic() - started < 2
    assert not media[1].exists()
    assert not media[2].exists()
    pending = [store.get(job.id) for job in jobs[1:]]
    assert [job.status for job in pending if job] == ["failed", "failed"]


def test_worker_processes_jobs_in_order(make_media: MakeMedia, tmp_path: Path) -> None:
    store = JobStore()
    transcriber = FakeTranscriber([Segment(start=0, end=1, text="hi")])
    worker = make_worker(store, transcriber, tmp_path)
    jobs = [store.create("ru"), store.create("hy")]
    worker.start()
    for job in jobs:
        worker.submit(job.id, make_media(f"{job.id}.mp4"))
    finished = wait_finished(store, [job.id for job in jobs])
    worker.stop()
    assert transcriber.calls == ["ru", "hy"]
    assert [job.status for job in finished] == ["done", "done"]


def test_worker_translates_into_requested_language(make_media: MakeMedia, tmp_path: Path) -> None:
    job = run_one(
        FakeTranscriber(DIALOGUE, detected="hy"),
        make_media("v.mp4"),
        tmp_path,
        translator=FakeTranslator(),
        translate_to="ru",
    )
    assert job.status == "done"
    assert job.translate_to == "ru"
    assert [s.translation for s in job.segments] == [None, "[hy>ru] Ողջույն"]
    assert job.error is None


def test_worker_keeps_transcript_when_translation_fails(
    make_media: MakeMedia, tmp_path: Path
) -> None:
    translator = FakeTranslator(error=TranslationError("Переводчик недоступен"))
    job = run_one(
        FakeTranscriber(DIALOGUE),
        make_media("v.mp4"),
        tmp_path,
        translator=translator,
        translate_to="en",
    )
    assert job.status == "done"
    assert [s.text for s in job.segments] == ["Привет", "Ողջույն"]
    assert [s.translation for s in job.segments] == [None, None]
    assert job.error == "Перевод не выполнен: Переводчик недоступен"


def test_worker_without_translation_request_does_not_translate(
    make_media: MakeMedia, tmp_path: Path
) -> None:
    translator = FakeTranslator()
    run_one(FakeTranscriber(DIALOGUE), make_media("v.mp4"), tmp_path, translator=translator)
    assert translator.calls == 0


def run_reel(transcriber: FakeTranscriber, media: Path, image: Path, work_dir: Path) -> Job:
    store = JobStore()
    job = store.create("en", kind="reel")
    worker = make_worker(store, transcriber, work_dir, render_ffmpeg=RENDER_FFMPEG)
    worker.start()
    worker.submit(job.id, media, image)
    [result] = wait_finished(store, [job.id])
    worker.stop()
    return result


@requires_libass
def test_worker_renders_reel_and_keeps_only_the_video(
    make_media: MakeMedia, image: Path, tmp_path: Path
) -> None:
    media = tmp_path / "in.mp4"
    make_media("v.mp4").rename(media)
    picture = tmp_path / "in.png"
    picture.write_bytes(image.read_bytes())
    transcriber = FakeTranscriber([Segment(start=0, end=0.8, text="Hello")], detected="en")

    job = run_reel(transcriber, media, picture, tmp_path)

    assert job.status == "done"
    assert job.kind == "reel"
    assert job.text == "Hello"
    assert transcriber.calls == ["en"]
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.mp4"]


def test_worker_fails_reel_on_bad_image(make_media: MakeMedia, tmp_path: Path) -> None:
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    transcriber = FakeTranscriber([Segment(start=0, end=0.8, text="Hello")], detected="en")

    job = run_reel(transcriber, make_media("v.mp4"), bad, tmp_path)

    assert job.status == "failed"
    assert job.error == REEL_ERROR_MESSAGE
    assert list(tmp_path.iterdir()) == []


@requires_libass
def test_worker_cuts_clip_and_keeps_only_the_video(make_media: MakeMedia, tmp_path: Path) -> None:
    media = tmp_path / "in.mp4"
    make_media("long.mp4", seconds=4).rename(media)
    transcriber = FakeTranscriber([Segment(start=0, end=0.8, text="Hello")], detected="en")
    store = JobStore()
    job = store.create("en", kind="clip", clip_start=1, clip_end=2.5)
    worker = make_worker(store, transcriber, tmp_path, render_ffmpeg=RENDER_FFMPEG)
    worker.start()
    worker.submit(job.id, media)
    [result] = wait_finished(store, [job.id])
    worker.stop()

    assert result.status == "done"
    assert result.text == "Hello"
    assert (result.clip_start, result.clip_end) == (1, 2.5)
    assert transcriber.calls == ["en"]
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.mp4"]


def run_clip(
    make_media: MakeMedia, tmp_path: Path, translator: FakeTranslator, translate_to: TargetLanguage
) -> Job:
    media = tmp_path / "in.mp4"
    make_media("long.mp4", seconds=3).rename(media)
    transcriber = FakeTranscriber([Segment(start=0, end=0.8, text="Hello")], detected="en")
    store = JobStore()
    job = store.create("auto", kind="clip", clip_start=0.5, clip_end=2, translate_to=translate_to)
    worker = make_worker(
        store, transcriber, tmp_path, translator=translator, render_ffmpeg=RENDER_FFMPEG
    )
    worker.start()
    worker.submit(job.id, media)
    [result] = wait_finished(store, [job.id])
    worker.stop()
    return result


@requires_libass
def test_worker_translates_clip_subtitles(make_media: MakeMedia, tmp_path: Path) -> None:
    translator = FakeTranslator()
    job = run_clip(make_media, tmp_path, translator, "ru")
    assert job.status == "done"
    assert job.error is None
    assert job.segments[0].translation == "[en>ru] Hello"
    assert translator.calls == 1
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.mp4"]


@requires_libass
def test_worker_keeps_original_subtitles_when_translation_fails(
    make_media: MakeMedia, tmp_path: Path
) -> None:
    job = run_clip(make_media, tmp_path, FakeTranslator(error=TranslationError("нет связи")), "ru")
    assert job.status == "done"
    assert job.error == "Перевод не выполнен: нет связи"
    assert job.segments[0].translation is None
    assert (tmp_path / f"{job.id}.mp4").exists()


def run_voiceover(speaker: FakeSpeaker, image: Path, work_dir: Path) -> Job:
    store = JobStore()
    job = store.create("en", kind="voiceover", text="Stay positive.", voice="chatterbox-male")
    worker = make_worker(
        store, FakeTranscriber([]), work_dir, speaker=speaker, render_ffmpeg=RENDER_FFMPEG
    )
    worker.start()
    worker.submit(job.id, image)
    [result] = wait_finished(store, [job.id])
    worker.stop()
    return result


def test_worker_voices_text_over_image(image: Path, tmp_path: Path) -> None:
    picture = tmp_path / "in.png"
    picture.write_bytes(image.read_bytes())
    speaker = FakeSpeaker()

    job = run_voiceover(speaker, picture, tmp_path)

    assert job.status == "done"
    assert job.text == "Stay positive."
    assert speaker.calls == [("Stay positive.", "chatterbox-male")]
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.mp4"]


def test_worker_fails_voiceover_when_speech_fails(image: Path, tmp_path: Path) -> None:
    picture = tmp_path / "in.png"
    picture.write_bytes(image.read_bytes())

    job = run_voiceover(FakeSpeaker(SpeechError("Модель озвучки не найдена")), picture, tmp_path)

    assert job.status == "failed"
    assert job.error == "Модель озвучки не найдена"
    assert list(tmp_path.iterdir()) == []


def run_sound_over_video(
    make_media: MakeMedia,
    work_dir: Path,
    transcriber: FakeTranscriber,
    captions: bool,
    piece: tuple[float | None, float | None] = (None, None),
) -> tuple[Job, FakeSpeaker]:
    background = work_dir / "background.mp4"
    make_media("background.mp4", audio=False, seconds=4).rename(background)
    sound = work_dir / "sound.mp4"
    make_media("sound.mp4", seconds=3).rename(sound)
    store = JobStore()
    job = store.create(
        "auto", kind="voiceover", captions=captions, clip_start=piece[0], clip_end=piece[1]
    )
    speaker = FakeSpeaker()
    worker = make_worker(store, transcriber, work_dir, speaker=speaker, render_ffmpeg=RENDER_FFMPEG)
    worker.start()
    worker.submit(job.id, background, sound)
    [result] = wait_finished(store, [job.id])
    worker.stop()
    return result, speaker


def test_worker_puts_sound_of_one_video_over_another_video(
    make_media: MakeMedia, tmp_path: Path
) -> None:
    job, speaker = run_sound_over_video(make_media, tmp_path, FakeTranscriber([]), False)

    assert job.status == "done"
    assert speaker.calls == []
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.mp4"]
    assert abs(probe_duration(tmp_path / f"{job.id}.mp4") - 3) < 0.3


def test_worker_loops_the_chosen_piece_of_the_background(
    make_media: MakeMedia, tmp_path: Path
) -> None:
    job, _ = run_sound_over_video(make_media, tmp_path, FakeTranscriber([]), False, (1.0, 2.0))

    assert job.status == "done"
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.mp4"]
    assert abs(probe_duration(tmp_path / f"{job.id}.mp4") - 3) < 0.3


@requires_libass
def test_worker_captions_the_borrowed_sound(make_media: MakeMedia, tmp_path: Path) -> None:
    transcriber = FakeTranscriber([Segment(start=0, end=0.8, text="Hello")], detected="en")

    job, _ = run_sound_over_video(make_media, tmp_path, transcriber, True)

    assert job.status == "done"
    assert job.captions is True
    assert [segment.text for segment in job.segments] == ["Hello"]
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.mp4"]


def tone_file(path: Path, seconds: float = 0.7) -> Path:
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-t",
            str(seconds),
            "-i",
            "sine=frequency=330",
            str(path),
        ],
        check=True,
    )
    return path


def test_worker_adds_music_to_voiceover_and_removes_it(image: Path, tmp_path: Path) -> None:
    picture = tmp_path / "in.png"
    picture.write_bytes(image.read_bytes())
    music = tone_file(tmp_path / "music.mp3")
    store = JobStore()
    job = store.create("en", kind="voiceover", text="Hi.", voice="kokoro-female", music_volume=0.3)
    worker = make_worker(
        store, FakeTranscriber([]), tmp_path, speaker=FakeSpeaker(), render_ffmpeg=RENDER_FFMPEG
    )
    worker.start()
    worker.submit(job.id, picture, music=music)
    [result] = wait_finished(store, [job.id])
    worker.stop()

    assert result.status == "done"
    assert result.music_volume == 0.3
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.mp4"]


@requires_libass
def test_worker_adds_music_to_clip(make_media: MakeMedia, tmp_path: Path) -> None:
    media = tmp_path / "in.mp4"
    make_media("long.mp4", seconds=3).rename(media)
    music = tone_file(tmp_path / "music.mp3")
    store = JobStore()
    job = store.create("en", kind="clip", clip_start=0.5, clip_end=2, music_volume=0.2)
    transcriber = FakeTranscriber([Segment(start=0, end=0.8, text="Hello")], detected="en")
    worker = make_worker(store, transcriber, tmp_path, render_ffmpeg=RENDER_FFMPEG)
    worker.start()
    worker.submit(job.id, media, music=music)
    [result] = wait_finished(store, [job.id])
    worker.stop()

    assert result.status == "done"
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.mp4"]


def run_download(downloader: FakeDownloader, work_dir: Path, mode: DownloadMode) -> Job:
    store = JobStore()
    job = store.create("auto", kind="download", source_url=YOUTUBE_URL, download_mode=mode)
    worker = make_worker(store, FakeTranscriber([]), work_dir, downloader=downloader)
    worker.start()
    worker.submit(job.id)
    [result] = wait_finished(store, [job.id])
    worker.stop()
    return result


def test_worker_downloads_video_and_keeps_it(tmp_path: Path) -> None:
    downloader = FakeDownloader()
    job = run_download(downloader, tmp_path, "video")
    assert job.status == "done"
    assert job.progress == 1.0
    assert job.title == "Me at the zoo: part 1/2"
    assert downloader.calls == [(YOUTUBE_URL, "video")]
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.mp4"]


def test_worker_downloads_audio_as_m4a(tmp_path: Path) -> None:
    job = run_download(FakeDownloader(), tmp_path, "audio")
    assert job.status == "done"
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.m4a"]


def test_worker_reports_download_failure(tmp_path: Path) -> None:
    downloader = FakeDownloader(error=DownloadError("Не удалось скачать видео: private"))
    job = run_download(downloader, tmp_path, "video")
    assert job.status == "failed"
    assert job.error == "Не удалось скачать видео: private"
    assert list(tmp_path.iterdir()) == []


def test_worker_fails_download_without_downloader(tmp_path: Path) -> None:
    store = JobStore()
    job = store.create("auto", kind="download", source_url=YOUTUBE_URL, download_mode="video")
    worker = make_worker(store, FakeTranscriber([]), tmp_path)
    worker.start()
    worker.submit(job.id)
    [result] = wait_finished(store, [job.id])
    worker.stop()
    assert result.status == "failed"
    assert result.error == NO_DOWNLOADER_MESSAGE


def run_cleanup_job(
    job: Job,
    store: JobStore,
    media: Path,
    work_dir: Path,
    inpainter: GrayInpainter | None = None,
) -> Job:
    worker = make_worker(
        store,
        FakeTranscriber([]),
        work_dir,
        text_detectors={"vision": FakeTextDetector()},
        render_ffmpeg="ffmpeg",
        inpainter=inpainter or GrayInpainter(),
    )
    worker.start()
    worker.submit(job.id, media)
    [result] = wait_finished(store, [job.id])
    worker.stop()
    return result


def test_worker_scans_video_for_text_and_keeps_it_for_cleaning(
    make_media: MakeMedia, tmp_path: Path
) -> None:
    media = tmp_path / "in.mov"
    make_media("v.mp4", seconds=3).rename(media)
    store = JobStore()
    job = run_cleanup_job(store.create("auto", kind="scan"), store, media, tmp_path)

    assert job.status == "done"
    assert [(r.kind, r.text, r.start) for r in job.regions] == [("text", "Follow", 0)]
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.mp4"]


def test_worker_scans_more_often_in_best_mode(make_media: MakeMedia, tmp_path: Path) -> None:
    media = tmp_path / "in.mov"
    make_media("v.mp4", seconds=3).rename(media)
    store = JobStore()
    scan = store.create("auto", kind="scan", clean_mode="best")
    job = run_cleanup_job(scan, store, media, tmp_path)

    assert job.status == "done", job.error
    assert [(r.start, r.end) for r in job.regions] == [(0, 0.5)]


def test_worker_wipes_chosen_regions(make_media: MakeMedia, tmp_path: Path) -> None:
    media = tmp_path / "in.mp4"
    make_media("v.mp4", seconds=2).rename(media)
    store = JobStore()
    wipe = Region(kind="logo", x=0.1, y=0.1, w=0.3, h=0.2, start=0, end=2)
    job = run_cleanup_job(
        store.create("auto", kind="cleanup", regions=[wipe]), store, media, tmp_path
    )

    assert job.status == "done"
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.mp4"]


def test_worker_reads_text_with_the_chosen_reader(make_media: MakeMedia, tmp_path: Path) -> None:
    media = tmp_path / "in.mov"
    make_media("v.mp4", seconds=3).rename(media)
    store = JobStore()
    job = store.create("auto", kind="scan", text_reader="rapid")
    worker = make_worker(
        store,
        FakeTranscriber([]),
        tmp_path,
        text_detectors={"vision": FakeTextDetector("Vision"), "rapid": FakeTextDetector("Rapid")},
        render_ffmpeg="ffmpeg",
    )
    worker.start()
    worker.submit(job.id, media)
    [result] = wait_finished(store, [job.id])
    worker.stop()

    assert result.status == "done", result.error
    assert [r.text for r in result.regions] == ["Rapid"]


def test_worker_explains_a_missing_text_reader(make_media: MakeMedia, tmp_path: Path) -> None:
    media = tmp_path / "in.mov"
    make_media("v.mp4", seconds=2).rename(media)
    store = JobStore()
    job = store.create("auto", kind="scan", text_reader="rapid")
    result = run_cleanup_job(job, store, media, tmp_path)

    assert result.status == "failed"
    assert result.error == NO_TEXT_DETECTOR_MESSAGE


def test_worker_reports_a_video_it_cannot_scan(tmp_path: Path) -> None:
    media = tmp_path / "in.mp4"
    media.write_bytes(b"not a video")
    store = JobStore()
    job = run_cleanup_job(store.create("auto", kind="scan"), store, media, tmp_path)

    assert job.status == "failed"
    assert job.error == "Не удалось открыть видео"
    assert list(tmp_path.iterdir()) == []


def run_edit(
    make_media: MakeMedia,
    tmp_path: Path,
    transcriber: FakeTranscriber,
    speaker: FakeSpeaker,
    **options: Any,
) -> Job:
    media = tmp_path / "in.mp4"
    make_media("long.mp4", seconds=4).rename(media)
    store = JobStore()
    job = store.create("auto", kind="edit", clip_start=0.5, clip_end=3.5, **options)
    worker = make_worker(
        store,
        transcriber,
        tmp_path,
        translator=FakeTranslator(),
        render_ffmpeg=RENDER_FFMPEG,
        speaker=speaker,
        text_detectors={"vision": FakeTextDetector()},
        inpainter=GrayInpainter(),
    )
    worker.start()
    worker.submit(job.id, media)
    [result] = wait_finished(store, [job.id])
    worker.stop()
    return result


ENGLISH = [Segment(start=0.2, end=1.2, text="Hello there"), Segment(start=1.6, end=2.5, text="Bye")]


@requires_libass
def test_worker_edits_video_with_cleaning_and_new_voice(
    make_media: MakeMedia, tmp_path: Path
) -> None:
    speaker = FakeSpeaker()
    job = run_edit(
        make_media,
        tmp_path,
        FakeTranscriber(ENGLISH, detected="en"),
        speaker,
        clean=True,
        voice="kokoro-male",
    )
    assert job.status == "done", job.error
    assert job.text == "Hello there\nBye"
    assert speaker.calls == [("Hello there", "kokoro-male"), ("Bye", "kokoro-male")]
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.mp4"]


@requires_libass
def test_worker_voices_the_english_translation(make_media: MakeMedia, tmp_path: Path) -> None:
    speaker = FakeSpeaker()
    segments = [Segment(start=0.2, end=1.2, text="Привет")]
    job = run_edit(
        make_media,
        tmp_path,
        FakeTranscriber(segments, detected="ru"),
        speaker,
        translate_to="en",
        voice="kokoro-female",
    )
    assert job.status == "done", job.error
    assert speaker.calls == [("[ru>en] Привет", "kokoro-female")]


@requires_libass
def test_worker_edits_without_voice_keeps_original_sound(
    make_media: MakeMedia, tmp_path: Path
) -> None:
    speaker = FakeSpeaker()
    job = run_edit(make_media, tmp_path, FakeTranscriber(ENGLISH, detected="en"), speaker)
    assert job.status == "done", job.error
    assert speaker.calls == []


@requires_libass
def test_worker_reads_own_text_instead_of_the_speech(make_media: MakeMedia, tmp_path: Path) -> None:
    speaker = FakeSpeaker()
    job = run_edit(
        make_media,
        tmp_path,
        FakeTranscriber([Segment(start=0.2, end=1.2, text="Привет")], detected="ru"),
        speaker,
        text="Stay positive. Keep going.",
        voice="kokoro-male",
    )
    assert job.status == "done", job.error
    assert speaker.calls == [("Stay positive.", "kokoro-male"), ("Keep going.", "kokoro-male")]
    assert job.text == "Stay positive.\nKeep going."
    assert job.detected_language == "en"
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.mp4"]


@requires_libass
def test_own_text_moves_the_progress_while_the_voice_reads(
    make_media: MakeMedia, tmp_path: Path
) -> None:
    seen: list[float] = []

    class Watching(dict[str, Job]):
        def __setitem__(self, key: str, value: Job) -> None:
            seen.append(value.progress)
            super().__setitem__(key, value)

    media = make_media("long.mp4", seconds=4)
    store = JobStore(Watching())
    job = store.create(
        "auto", kind="edit", clip_start=0, clip_end=3, text="One. Two.", voice="kokoro-male"
    )
    runner = JobRunner(
        store, FakeTranscriber([]), tmp_path, render_ffmpeg=RENDER_FFMPEG, speaker=FakeSpeaker()
    )
    runner.run(job.id, media, None, None)
    assert seen == sorted(seen)
    assert [step for step in seen if 0 < step <= 0.4] == [0.2, 0.4]


def test_worker_fails_when_own_text_is_too_long(make_media: MakeMedia, tmp_path: Path) -> None:
    job = run_edit(
        make_media,
        tmp_path,
        FakeTranscriber([]),
        FakeSpeaker(),
        text="One. Two. Three. Four. Five.",
        voice="kokoro-male",
    )
    assert job.status == "failed"
    assert job.error is not None and "Текст слишком длинный" in job.error
    assert list(tmp_path.iterdir()) == []


def test_worker_refuses_a_non_english_voice(make_media: MakeMedia, tmp_path: Path) -> None:
    job = run_edit(
        make_media,
        tmp_path,
        FakeTranscriber([Segment(start=0.2, end=1.2, text="Привет")], detected="ru"),
        FakeSpeaker(),
        voice="kokoro-female",
    )
    assert job.status == "failed"
    assert job.error == ENGLISH_ONLY_MESSAGE
    assert list(tmp_path.iterdir()) == []


def test_worker_takes_a_still_background_from_later_frames(
    make_media: MakeMedia, tmp_path: Path
) -> None:
    media = tmp_path / "in.mp4"
    make_media("v.mp4", seconds=2).rename(media)
    store = JobStore()
    wipe = Region(kind="logo", x=0.1, y=0.1, w=0.3, h=0.2, start=0, end=1)
    inpainter = GrayInpainter()
    job = store.create("auto", kind="cleanup", regions=[wipe], clean_mode="quality")
    result = run_cleanup_job(job, store, media, tmp_path, inpainter)

    assert result.status == "done", result.error
    assert inpainter.calls == 0
    assert [p.name for p in tmp_path.iterdir()] == [f"{job.id}.mp4"]


def test_worker_paints_what_later_frames_cannot_show_in_best_mode(
    make_media: MakeMedia, tmp_path: Path
) -> None:
    media = tmp_path / "in.mp4"
    make_media("v.mp4", seconds=2).rename(media)
    store = JobStore()
    wipe = Region(kind="logo", x=0.1, y=0.1, w=0.3, h=0.2, start=0, end=1)
    inpainter = GrayInpainter()
    job = store.create("auto", kind="cleanup", regions=[wipe], clean_mode="best")
    result = run_cleanup_job(job, store, media, tmp_path, inpainter)

    assert result.status == "done", result.error
    assert 0 < inpainter.calls < 15


def test_worker_wipes_fast_without_the_painter(make_media: MakeMedia, tmp_path: Path) -> None:
    media = tmp_path / "in.mp4"
    make_media("v.mp4", seconds=2).rename(media)
    store = JobStore()
    wipe = Region(kind="logo", x=0.1, y=0.1, w=0.3, h=0.2, start=0, end=1)
    inpainter = GrayInpainter()
    job = store.create("auto", kind="cleanup", regions=[wipe], clean_mode="fast")
    result = run_cleanup_job(job, store, media, tmp_path, inpainter)

    assert result.status == "done", result.error
    assert inpainter.calls == 0
