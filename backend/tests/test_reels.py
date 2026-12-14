import subprocess
from pathlib import Path

import pytest

from app.reels import (
    Music,
    RenderError,
    build_ass,
    build_captions,
    clip_range_error,
    format_ass_time,
    group_words,
    render_clip,
    render_reel,
)
from app.schemas import Span
from app.transcription import TranscribedSegment
from tests.conftest import RENDER_FFMPEG, MakeMedia, requires_libass


def word(start: float, end: float, text: str) -> Span:
    return Span(start=start, end=end, text=text)


def texts(groups: list[list[Span]]) -> list[list[str]]:
    return [[w.text for w in group] for group in groups]


def test_group_words_limits_words_per_line() -> None:
    words = [word(i * 0.3, i * 0.3 + 0.25, f"w{i}") for i in range(7)]
    assert texts(group_words(words, max_words=3)) == [
        ["w0", "w1", "w2"],
        ["w3", "w4", "w5"],
        ["w6"],
    ]


def test_group_words_breaks_after_sentence_end() -> None:
    words = [word(0, 0.2, "Hi."), word(0.3, 0.5, "How"), word(0.6, 0.8, "are")]
    assert texts(group_words(words)) == [["Hi."], ["How", "are"]]


def test_group_words_breaks_on_long_pause() -> None:
    words = [word(0, 0.2, "one"), word(0.3, 0.5, "two"), word(2.0, 2.2, "three")]
    assert texts(group_words(words)) == [["one", "two"], ["three"]]


def test_group_words_limits_characters_per_line() -> None:
    words = [word(0, 0.2, "extraordinarily"), word(0.3, 0.5, "complicated"), word(0.6, 0.8, "x")]
    assert texts(group_words(words, max_chars=20)) == [["extraordinarily"], ["complicated", "x"]]


def test_group_words_strips_spaces_and_drops_empty_words() -> None:
    words = [word(0, 0.2, " Hello"), word(0.3, 0.4, "  "), word(0.5, 0.7, " world")]
    assert texts(group_words(words)) == [["Hello", "world"]]


def test_format_ass_time() -> None:
    assert format_ass_time(0) == "0:00:00.00"
    assert format_ass_time(3725.456) == "1:02:05.46"


def test_build_ass_highlights_each_word_in_turn() -> None:
    words = [word(1.0, 1.4, " Hello"), word(1.5, 1.9, " world.")]
    ass = build_ass(words)

    assert "PlayResX: 1080" in ass
    assert "PlayResY: 1920" in ass
    dialogue = [line for line in ass.splitlines() if line.startswith("Dialogue:")]
    assert dialogue == [
        "Dialogue: 0,0:00:01.00,0:00:01.50,Default,,0,0,0,,{\\c&H00FFFF&}Hello{\\r} world.",
        "Dialogue: 0,0:00:01.50,0:00:01.90,Default,,0,0,0,,Hello {\\c&H00FFFF&}world.{\\r}",
    ]


def test_build_ass_escapes_override_characters() -> None:
    ass = build_ass([word(0, 1, "{a\\b}")])
    assert "(a/b)" in ass


def probe(path: Path, entries: str) -> str:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            entries,
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


@requires_libass
def test_render_reel_makes_vertical_video_with_audio(
    tmp_path: Path, image: Path, make_media: MakeMedia
) -> None:
    media = make_media("clip.mp4", seconds=2)
    subtitles = tmp_path / "subs.ass"
    subtitles.write_text(build_ass([word(0.1, 0.9, "Hello"), word(1.0, 1.8, "world")]))
    target = tmp_path / "reel.mp4"

    render_reel(image, media, subtitles, target, RENDER_FFMPEG)

    assert probe(target, "stream=codec_type").split() == ["video", "audio"]
    assert probe(target, "stream=width,height").split()[:2] == ["1080", "1920"]
    assert float(probe(target, "format=duration")) == pytest.approx(2, abs=0.3)


def test_render_reel_fails_on_bad_image(tmp_path: Path, make_media: MakeMedia) -> None:
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    subtitles = tmp_path / "subs.ass"
    subtitles.write_text(build_ass([word(0, 1, "hi")]))
    target = tmp_path / "reel.mp4"

    with pytest.raises(RenderError):
        render_reel(bad, make_media("clip.mp4"), subtitles, target, RENDER_FFMPEG)
    assert not target.exists()


def test_build_ass_keeps_line_until_next_line_after_short_pause() -> None:
    words = [word(0, 0.5, "Hi."), word(0.7, 1.0, "Bye."), word(3.0, 3.5, "Later.")]
    dialogue = [line for line in build_ass(words).splitlines() if line.startswith("Dialogue:")]
    assert [line.split(",")[1:3] for line in dialogue] == [
        ["0:00:00.00", "0:00:00.70"],
        ["0:00:00.70", "0:00:01.00"],
        ["0:00:03.00", "0:00:03.50"],
    ]


@requires_libass
def test_render_clip_cuts_piece_into_vertical_video(tmp_path: Path, make_media: MakeMedia) -> None:
    media = make_media("long.mp4", seconds=6)
    subtitles = tmp_path / "subs.ass"
    subtitles.write_text(build_ass([word(0.1, 0.9, "Hello")]))
    target = tmp_path / "clip.mp4"

    render_clip(media, 2, 1.5, subtitles, target, RENDER_FFMPEG)

    assert probe(target, "stream=codec_type").split() == ["video", "audio"]
    assert probe(target, "stream=width,height").split()[:2] == ["1080", "1920"]
    assert float(probe(target, "format=duration")) == pytest.approx(1.5, abs=0.25)


@requires_libass
def test_render_clip_can_swap_the_sound_for_a_new_voice(
    tmp_path: Path, make_media: MakeMedia
) -> None:
    media = make_media("long.mp4", seconds=3)
    voice = make_media("voice.m4a", seconds=3, silent=True)
    subtitles = tmp_path / "subs.ass"
    subtitles.write_text(build_ass([word(0.1, 0.9, "Hello")]))
    target = tmp_path / "clip.mp4"

    render_clip(media, 0, 2, subtitles, target, RENDER_FFMPEG, voice=voice)

    assert probe(target, "stream=codec_type").split() == ["video", "audio"]
    assert loudest(target) < -80


@requires_libass
def test_render_clip_mixes_music_under_the_new_voice(tmp_path: Path, make_media: MakeMedia) -> None:
    media = make_media("long.mp4", seconds=3)
    voice = make_media("voice.m4a", seconds=3, silent=True)
    tune = make_media("tune.m4a", seconds=3)
    subtitles = tmp_path / "subs.ass"
    subtitles.write_text(build_ass([word(0.1, 0.9, "Hello")]))
    target = tmp_path / "clip.mp4"

    render_clip(media, 0, 2, subtitles, target, RENDER_FFMPEG, Music(tune, 0.5), voice=voice)

    assert loudest(target) > -40


def test_render_clip_fails_on_bad_video(tmp_path: Path) -> None:
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    subtitles = tmp_path / "subs.ass"
    subtitles.write_text(build_ass([word(0, 1, "hi")]))
    target = tmp_path / "clip.mp4"

    with pytest.raises(RenderError):
        render_clip(bad, 0, 1, subtitles, target, RENDER_FFMPEG)
    assert not target.exists()


def test_clip_range_error_has_no_upper_limit() -> None:
    assert clip_range_error(0, 3 * 3600) is None


def segment(start: float, end: float, text: str) -> TranscribedSegment:
    words = text.split()
    step = (end - start) / len(words)
    return TranscribedSegment(
        start=start,
        end=end,
        text=text,
        words=[word(start + i * step, start + (i + 1) * step, w) for i, w in enumerate(words)],
    )


def dialogue_of(ass: str) -> list[str]:
    return [line.split(",", 9)[-1] for line in ass.splitlines() if line.startswith("Dialogue:")]


def test_build_captions_splits_translation_into_short_lines() -> None:
    ass = build_captions([segment(0, 6, "one two three")], ["раз два три четыре пять шесть"])
    lines = [line for line in ass.splitlines() if line.startswith("Dialogue:")]
    assert dialogue_of(ass) == ["раз два три", "четыре пять шесть"]
    assert [line.split(",")[1:3] for line in lines] == [
        ["0:00:00.00", "0:00:02.25"],
        ["0:00:02.25", "0:00:06.00"],
    ]


def test_build_captions_highlights_words_of_untranslated_segments() -> None:
    ass = build_captions(
        [segment(0, 1, "Hello"), segment(1, 2, "Привет")],
        [None, None],
    )
    assert dialogue_of(ass) == [
        "{\\c&H00FFFF&}Hello{\\r} Привет",
        "Hello {\\c&H00FFFF&}Привет{\\r}",
    ]


def test_build_captions_mixes_translated_and_original_segments() -> None:
    ass = build_captions([segment(0, 1, "Hello"), segment(1, 2, "Привет")], ["Привет", None])
    assert dialogue_of(ass) == ["Привет", "{\\c&H00FFFF&}Привет{\\r}"]


def test_render_reel_without_subtitles(tmp_path: Path, image: Path, make_media: MakeMedia) -> None:
    target = tmp_path / "reel.mp4"
    render_reel(image, make_media("clip.mp4", seconds=2), None, target, RENDER_FFMPEG)
    assert probe(target, "stream=codec_type").split() == ["video", "audio"]
    assert list(tmp_path.iterdir()) == [target]


def lavfi_audio(path: Path, source: str, seconds: float) -> Path:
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
            source,
            str(path),
        ],
        check=True,
    )
    return path


def loudest(path: Path) -> float:
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
    )
    line = next(line for line in result.stderr.splitlines() if "max_volume" in line)
    return float(line.split("max_volume:")[1].split()[0])


def test_render_reel_mixes_looped_music_under_voice(tmp_path: Path, image: Path) -> None:
    voice = lavfi_audio(tmp_path / "voice.wav", "anullsrc=r=24000:cl=mono", 3)
    music = lavfi_audio(tmp_path / "music.mp3", "sine=frequency=330", 0.7)
    target = tmp_path / "reel.mp4"

    render_reel(image, voice, None, target, RENDER_FFMPEG, Music(music, 0.5), 3)

    assert float(probe(target, "format=duration")) == pytest.approx(3, abs=0.2)
    assert loudest(target) > -40


def test_render_reel_without_music_keeps_silence(tmp_path: Path, image: Path) -> None:
    voice = lavfi_audio(tmp_path / "voice.wav", "anullsrc=r=24000:cl=mono", 2)
    target = tmp_path / "reel.mp4"

    render_reel(image, voice, None, target, RENDER_FFMPEG)

    assert loudest(target) < -80


@requires_libass
def test_render_clip_mixes_music(tmp_path: Path, make_media: MakeMedia) -> None:
    media = make_media("long.mp4", seconds=6, silent=True)
    music = lavfi_audio(tmp_path / "music.mp3", "sine=frequency=330", 1)
    subtitles = tmp_path / "subs.ass"
    subtitles.write_text(build_ass([word(0.1, 0.9, "Hello")]))
    target = tmp_path / "clip.mp4"

    render_clip(media, 2, 2.5, subtitles, target, RENDER_FFMPEG, Music(music, 0.5))

    assert float(probe(target, "format=duration")) == pytest.approx(2.5, abs=0.25)
    assert loudest(target) > -40
