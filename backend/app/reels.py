import subprocess
from pathlib import Path
from typing import NamedTuple

from app.audio import piece_args
from app.schemas import Span
from app.transcription import TranscribedSegment
from app.uploads import VIDEO_EXTENSIONS

WIDTH = 1080
HEIGHT = 1920
FPS = 30
HIGHLIGHT = "{\\c&H00FFFF&}"
RESET = "{\\r}"
SENTENCE_END = (".", "!", "?")
MAX_PAUSE_SECONDS = 0.6
MUSIC_FADE_IN_SECONDS = 1.0
MUSIC_FADE_OUT_SECONDS = 2.0
CROSSFADE_SECONDS = 0.25
SAMPLE_RATE = 48000
LOUDNESS = "loudnorm=I=-16:TP=-1.5:LRA=11"
SILENCE = f"anullsrc=r={SAMPLE_RATE}:cl=stereo"

ASS_HEADER = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {WIDTH}
PlayResY: {HEIGHT}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, \
Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, \
Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial Black,86,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,\
-1,0,0,0,100,100,0,0,1,6,3,2,100,100,620,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

ENCODE_ARGS = [
    "-c:v",
    "libx264",
    "-preset",
    "veryfast",
    "-crf",
    "20",
    "-pix_fmt",
    "yuv420p",
    "-c:a",
    "aac",
    "-b:a",
    "192k",
    "-movflags",
    "+faststart",
]

BACKGROUND_FILTER = (
    f"[0:v]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
    f"crop={WIDTH}:{HEIGHT},gblur=sigma=40,eq=brightness=-0.25[bg];"
    f"[0:v]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease[fg];"
    "[bg][fg]overlay=(W-w)/2:(H-h)/2"
)


def fill_picture(area: int = HEIGHT) -> str:
    return (
        f"[0:v]scale={WIDTH}:{area}:force_original_aspect_ratio=increase,"
        f"crop={WIDTH}:{area},setsar=1"
    )


class RenderError(Exception):
    pass


class Layer(NamedTuple):
    path: Path
    seconds: float | None = None


class Music(NamedTuple):
    path: Path
    volume: float


def _music_input(music: Music | None) -> list[str]:
    return ["-stream_loop", "-1", "-i", str(music.path.resolve())] if music else []


def _audio_graph(voice: str, music_index: int, music: Music, duration: float) -> str:
    fade_out = max(duration - MUSIC_FADE_OUT_SECONDS, 0)
    return (
        f"[{music_index}:a]volume={music.volume},afade=t=in:d={MUSIC_FADE_IN_SECONDS},"
        f"afade=t=out:st={fade_out}:d={MUSIC_FADE_OUT_SECONDS}[music];"
        f"{voice}[music]amix=inputs=2:duration=first:normalize=0[a]"
    )


def clip_range_error(start: float, end: float) -> str | None:
    if start < 0:
        return "Начало не может быть меньше нуля"
    if end <= start:
        return "Конец должен быть позже начала"
    return None


def group_words(words: list[Span], max_words: int = 3, max_chars: int = 20) -> list[list[Span]]:
    groups: list[list[Span]] = []
    current: list[Span] = []
    for raw in words:
        text = raw.text.strip()
        if not text:
            continue
        item = raw.model_copy(update={"text": text})
        if current and _breaks_before(current, item, max_words, max_chars):
            groups.append(current)
            current = []
        current.append(item)
    if current:
        groups.append(current)
    return groups


def _breaks_before(current: list[Span], item: Span, max_words: int, max_chars: int) -> bool:
    last = current[-1]
    length = sum(len(w.text) + 1 for w in current) + len(item.text)
    return (
        len(current) >= max_words
        or length > max_chars
        or last.text.endswith(SENTENCE_END)
        or item.start - last.end > MAX_PAUSE_SECONDS
    )


def format_ass_time(seconds: float) -> str:
    centis = round(seconds * 100)
    hours, rest = divmod(centis, 360000)
    minutes, rest = divmod(rest, 6000)
    secs, centis = divmod(rest, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def _escape(text: str) -> str:
    return text.translate(str.maketrans("{}\\", "()/"))


def _event(start: float, end: float, text: str) -> str:
    return f"Dialogue: 0,{format_ass_time(start)},{format_ass_time(end)},Default,,0,0,0,,{text}"


def _word_events(words: list[Span]) -> list[str]:
    events: list[str] = []
    groups = group_words(words)
    for number, group in enumerate(groups):
        following = [*group[1:], *groups[number + 1][:1]] if number + 1 < len(groups) else group[1:]
        for index, current in enumerate(group):
            nxt = following[index] if index < len(following) else None
            close = nxt is not None and nxt.start - current.end <= MAX_PAUSE_SECONDS
            end = nxt.start if nxt is not None and close else current.end
            text = " ".join(
                f"{HIGHLIGHT}{_escape(w.text)}{RESET}" if i == index else _escape(w.text)
                for i, w in enumerate(group)
            )
            events.append(_event(current.start, end, text))
    return events


def _phrase_events(start: float, end: float, text: str) -> list[str]:
    tokens = text.split()
    total = sum(len(token) for token in tokens)
    if not total:
        return []
    per_char = (end - start) / total
    words: list[Span] = []
    cursor = start
    for token in tokens:
        words.append(Span(start=cursor, end=cursor + len(token) * per_char, text=token))
        cursor = words[-1].end
    return [
        _event(group[0].start, group[-1].end, _escape(" ".join(w.text for w in group)))
        for group in group_words(words)
    ]


def _document(events: list[str]) -> str:
    return "\n".join([ASS_HEADER.rstrip("\n"), *events]) + "\n"


def build_ass(words: list[Span]) -> str:
    return _document(_word_events(words))


def build_captions(segments: list[TranscribedSegment], translations: list[str | None]) -> str:
    events: list[str] = []
    pending: list[Span] = []
    for segment, translation in zip(segments, translations, strict=True):
        if translation:
            events += _word_events(pending)
            pending = []
            events += _phrase_events(segment.start, segment.end, translation)
        else:
            pending += segment.words
    events += _word_events(pending)
    return _document(events)


def _run(command: list[str], cwd: Path | None = None) -> None:
    result = subprocess.run(command, capture_output=True, text=True, check=False, cwd=cwd)
    if result.returncode != 0:
        lines = result.stderr.strip().splitlines()
        raise RenderError(lines[-1] if lines else "ffmpeg failed")


def render_reel(
    image: Path,
    media: Path,
    subtitles: Path | None,
    target: Path,
    ffmpeg: str,
    music: Music | None = None,
    duration: float = 0.0,
    piece: tuple[float | None, float | None] = (None, None),
) -> None:
    if image.suffix.lower() in VIDEO_EXTENSIONS:
        _render_over_video(image, media, subtitles, target, ffmpeg, music, duration, piece)
        return
    background = target.with_suffix(".bg.png")
    base = [ffmpeg, "-nostdin", "-loglevel", "error", "-y"]
    graph = [f"[0:v]ass={subtitles.name}[v]" if subtitles else "[0:v]null[v]"]
    if music:
        graph.append(_audio_graph("[1:a:0]", 2, music, duration))
    try:
        _run(
            [
                *base,
                "-i",
                str(image),
                "-filter_complex",
                BACKGROUND_FILTER,
                "-frames:v",
                "1",
                str(background),
            ]
        )
        _run(
            [
                *base,
                "-loop",
                "1",
                "-framerate",
                str(FPS),
                "-i",
                str(background.resolve()),
                "-i",
                str(media.resolve()),
                *_music_input(music),
                "-filter_complex",
                ";".join(graph),
                "-map",
                "[v]",
                "-map",
                "[a]" if music else "1:a:0",
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-tune",
                "stillimage",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
                "-r",
                str(FPS),
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
                "-movflags",
                "+faststart",
                str(target.resolve()),
            ],
            cwd=subtitles.parent if subtitles else None,
        )
    except RenderError:
        target.unlink(missing_ok=True)
        raise
    finally:
        background.unlink(missing_ok=True)


def _render_over_video(
    video: Path,
    media: Path,
    subtitles: Path | None,
    target: Path,
    ffmpeg: str,
    music: Music | None,
    duration: float,
    piece: tuple[float | None, float | None],
) -> None:
    start, end = piece
    length = None if end is None else end - (start or 0)
    background = target.with_suffix(".bg.mp4")
    captions = f",ass={subtitles.name}" if subtitles else ""
    graph = [f"{BACKGROUND_FILTER},fps={FPS}{captions}[v]"]
    if music:
        graph.append(_audio_graph("[1:a:0]", 2, music, duration))
    try:
        _run(
            [
                *(ffmpeg, "-nostdin", "-loglevel", "error", "-y"),
                *piece_args(start, length),
                *("-i", str(video.resolve()), "-map", "0:v:0", "-an"),
                *("-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"),
                str(background.resolve()),
            ]
        )
        _run(
            [
                ffmpeg,
                "-nostdin",
                "-loglevel",
                "error",
                "-y",
                "-stream_loop",
                "-1",
                "-i",
                str(background.resolve()),
                "-i",
                str(media.resolve()),
                *_music_input(music),
                "-filter_complex",
                ";".join(graph),
                "-map",
                "[v]",
                "-map",
                "[a]" if music else "1:a:0",
                "-t",
                str(duration),
                *ENCODE_ARGS,
                str(target.resolve()),
            ],
            cwd=subtitles.parent if subtitles else None,
        )
    except RenderError:
        target.unlink(missing_ok=True)
        raise
    finally:
        background.unlink(missing_ok=True)


class Overlay(NamedTuple):
    subtitles: Path
    music: Music | None
    layers: list[Layer]


def _compose(
    inputs: list[str],
    count: int,
    picture: str,
    sound: tuple[str, str],
    overlay: Overlay,
    duration: float,
    target: Path,
    ffmpeg: str,
    joining: list[str] | None = None,
) -> None:
    music, layers = overlay.music, overlay.layers
    graph = [*(joining or []), f"{picture},ass={overlay.subtitles.name}[v0]"]
    first = count + (1 if music else 0)
    for index, layer in enumerate(layers):
        shown = f":enable='lte(t,{layer.seconds})'" if layer.seconds else ""
        graph += [
            f"[{first + index}:v]scale={WIDTH}:{HEIGHT}[layer{index}]",
            f"[v{index}][layer{index}]overlay=0:0{shown}[v{index + 1}]",
        ]
    graph[-1] = graph[-1].removesuffix(f"[v{len(layers)}]") + "[v]"
    if music:
        graph.append(_audio_graph(sound[0], count, music, duration))
    try:
        _run(
            [
                *(ffmpeg, "-nostdin", "-loglevel", "error", "-y"),
                *inputs,
                *_music_input(music),
                *(arg for layer in layers for arg in ("-i", str(layer.path.resolve()))),
                *("-filter_complex", ";".join(graph), "-map", "[v]"),
                *("-map", "[a]" if music else sound[1]),
                *ENCODE_ARGS,
                str(target.resolve()),
            ],
            cwd=overlay.subtitles.parent,
        )
    except RenderError:
        target.unlink(missing_ok=True)
        raise


def render_clip(
    media: Path,
    start: float,
    duration: float,
    subtitles: Path,
    target: Path,
    ffmpeg: str,
    music: Music | None = None,
    voice: Path | None = None,
    brand: Path | None = None,
    picture: str = BACKGROUND_FILTER,
    heading: Layer | None = None,
) -> None:
    sound = 1 if voice else 0
    inputs = [
        *piece_args(start, duration),
        *("-i", str(media.resolve())),
        *(["-i", str(voice.resolve())] if voice else []),
    ]
    _compose(
        inputs,
        sound + 1,
        picture,
        (f"[{sound}:a:0]", f"{sound}:a:0"),
        Overlay(subtitles, music, layers_of(brand, heading)),
        duration,
        target,
        ffmpeg,
    )


def layers_of(brand: Path | None, heading: Layer | None) -> list[Layer]:
    return [layer for layer in (Layer(brand) if brand else None, heading) if layer]


def _has_audio(media: Path) -> bool:
    result = subprocess.run(
        [
            *("ffprobe", "-v", "error", "-select_streams", "a"),
            *("-show_entries", "stream=index", "-of", "csv=p=0", str(media)),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return bool(result.stdout.strip())


def render_part(
    media: Path,
    duration: float,
    picture: str,
    target: Path,
    ffmpeg: str,
    sound: Path | None = None,
    cwd: Path | None = None,
    start: float = 0.0,
) -> None:
    heard = sound or media
    silent = not _has_audio(heard)
    voice = ["-f", "lavfi", "-t", str(duration), "-i", SILENCE] if silent else ["-i", str(heard)]
    sound_input = "1:a:0" if sound or silent else "0:a:0"
    graph = (
        f"{picture},fps={FPS},format=yuv420p[v];"
        f"[{sound_input}]{LOUDNESS},aresample={SAMPLE_RATE},aformat=channel_layouts=stereo[a]"
    )
    try:
        _run(
            [
                *(ffmpeg, "-nostdin", "-loglevel", "error", "-y"),
                *("-ss", str(start), "-t", str(duration), "-i", str(media.resolve())),
                *(voice if sound or silent else []),
                *("-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-t", str(duration)),
                *("-c:v", "libx264", "-preset", "veryfast", "-crf", "18"),
                *("-c:a", "aac", "-b:a", "192k", str(target.resolve())),
            ],
            cwd=cwd,
        )
    except RenderError:
        target.unlink(missing_ok=True)
        raise


def join_parts(
    first: Path,
    second: Path,
    first_length: float,
    total: float,
    fade: float,
    overlay: Overlay,
    target: Path,
    ffmpeg: str,
) -> None:
    if fade:
        picture = f"[0:v][1:v]xfade=transition=fade:duration={fade}:offset={first_length - fade}"
        joining = [f"[0:a][1:a]acrossfade=d={fade}[joined]"]
    else:
        picture = "[vjoined]null"
        joining = ["[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[vjoined][joined]"]
    _compose(
        ["-i", str(first.resolve()), "-i", str(second.resolve())],
        2,
        picture,
        ("[joined]", "[joined]"),
        overlay,
        total,
        target,
        ffmpeg,
        joining,
    )


def cut_video(media: Path, start: float, duration: float, target: Path, ffmpeg: str) -> None:
    try:
        _run(
            [
                *(ffmpeg, "-nostdin", "-loglevel", "error", "-y"),
                *piece_args(start, duration),
                *("-i", str(media), "-map", "0:v:0", "-map", "0:a:0"),
                *("-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"),
                *("-c:a", "aac", "-b:a", "192k", str(target)),
            ]
        )
    except RenderError:
        target.unlink(missing_ok=True)
        raise


def cut_audio(source: Path, start: float, end: float | None, target: Path, ffmpeg: str) -> None:
    duration = None if end is None else end - start
    try:
        _run(
            [
                *(ffmpeg, "-nostdin", "-loglevel", "error", "-y"),
                *piece_args(start, duration),
                *("-i", str(source), "-map", "0:a:0", "-c:a", "aac", "-b:a", "192k", str(target)),
            ]
        )
    except RenderError:
        target.unlink(missing_ok=True)
        raise
