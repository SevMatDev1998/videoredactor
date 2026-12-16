import re
import subprocess
import wave
from pathlib import Path
from typing import NamedTuple

from app.schemas import Voice
from app.transcription import ProgressCallback
from app.tts import Phrase, Speaker, SpeechError, ignore_progress

MAX_SPEED = 1.5
SAMPLE_RATE = 24000
SENTENCE_PAUSE_SECONDS = 0.25
SENTENCE_BREAK = re.compile(r"(?<=[.!?…])\s+|\n+")
TRIM_SILENCE = (
    "silenceremove=start_periods=1:start_threshold=-50dB,areverse,"
    "silenceremove=start_periods=1:start_threshold=-50dB,areverse"
)


class Line(NamedTuple):
    start: float
    end: float
    text: str


class Placed(NamedTuple):
    part: Path
    start: float
    speed: float


def speed_for(spoken: float, slot: float) -> float:
    if slot <= 0:
        return MAX_SPEED
    return min(max(spoken / slot, 1.0), MAX_SPEED)


def _ffmpeg(args: list[str], ffmpeg: str) -> None:
    result = subprocess.run(
        [ffmpeg, "-nostdin", "-loglevel", "error", "-y", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        lines = result.stderr.strip().splitlines()
        raise SpeechError(f"Не удалось собрать новый голос: {lines[-1] if lines else ''}")


def _seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as wav:
        return wav.getnframes() / wav.getframerate()


def _speak_trimmed(
    speaker: Speaker,
    texts: list[str],
    voice: Voice,
    targets: list[Path],
    ffmpeg: str,
    on_progress: ProgressCallback,
) -> None:
    raws = [target.with_suffix(".raw.wav") for target in targets]
    try:
        phrases = [Phrase(text, raw) for text, raw in zip(texts, raws, strict=True)]
        speaker.speak_all(phrases, voice, on_progress)
        for raw, target in zip(raws, targets, strict=True):
            args = ["-i", str(raw), "-af", TRIM_SILENCE, "-ac", "1", "-ar", str(SAMPLE_RATE)]
            _ffmpeg([*args, "-c:a", "pcm_s16le", str(target)], ffmpeg)
    finally:
        for raw in raws:
            raw.unlink(missing_ok=True)


def _part_paths(target: Path, count: int) -> list[Path]:
    return [target.with_name(f"{target.stem}.{index}.wav") for index in range(count)]


def _mix(placed: list[Placed], duration: float, target: Path, ffmpeg: str) -> None:
    inputs: list[str] = []
    filters: list[str] = []
    for index, (part, start, speed) in enumerate(placed):
        inputs += ["-i", str(part)]
        delay = round(start * 1000)
        filters.append(f"[{index}:a]atempo={speed:.3f},adelay={delay}:all=1[s{index}]")
    silence = f"anullsrc=r={SAMPLE_RATE}:cl=mono"
    inputs += ["-f", "lavfi", "-t", f"{duration:.3f}", "-i", silence]
    mixed = "".join(f"[s{index}]" for index in range(len(placed)))
    filters.append(
        f"[{len(placed)}:a]{mixed}amix=inputs={len(placed) + 1}:duration=first:normalize=0[a]"
    )
    _ffmpeg(
        [
            *inputs,
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[a]",
            *("-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le"),
            str(target),
        ],
        ffmpeg,
    )


def dub(
    lines: list[Line],
    duration: float,
    speaker: Speaker,
    voice: Voice,
    target: Path,
    ffmpeg: str = "ffmpeg",
    on_progress: ProgressCallback = ignore_progress,
) -> None:
    parts = _part_paths(target, len(lines))
    try:
        texts = [line.text for line in lines]
        _speak_trimmed(speaker, texts, voice, parts, ffmpeg, on_progress)
        placed: list[Placed] = []
        for index, (line, part) in enumerate(zip(lines, parts, strict=True)):
            following = lines[index + 1].start if index + 1 < len(lines) else duration
            speed = speed_for(_seconds(part), following - line.start)
            placed.append(Placed(part, line.start, speed))
        _mix(placed, duration, target, ffmpeg)
    finally:
        for part in parts:
            part.unlink(missing_ok=True)


def split_sentences(text: str) -> list[str]:
    sentences = (part.strip() for part in SENTENCE_BREAK.split(text))
    return [part for part in sentences if any(char.isalnum() for char in part)]


def narrate(
    text: str,
    duration: float,
    speaker: Speaker,
    voice: Voice,
    target: Path,
    ffmpeg: str = "ffmpeg",
    on_progress: ProgressCallback = ignore_progress,
) -> list[Line]:
    sentences = split_sentences(text)
    parts = _part_paths(target, len(sentences))
    try:
        _speak_trimmed(speaker, sentences, voice, parts, ffmpeg, on_progress)
        lengths = [_seconds(part) for part in parts]
        spoken = sum(lengths) + SENTENCE_PAUSE_SECONDS * (len(lengths) - 1)
        if spoken > duration * MAX_SPEED:
            raise SpeechError(
                f"Текст слишком длинный: голос читает его {spoken:.0f} с, "
                f"а выбранный кусок видео {duration:.0f} с. "
                "Сократи текст или выбери кусок длиннее"
            )
        speed = speed_for(spoken, duration)
        lines: list[Line] = []
        cursor = 0.0
        for sentence, seconds in zip(sentences, lengths, strict=True):
            end = cursor + seconds / speed
            lines.append(Line(cursor, end, sentence))
            cursor = end + SENTENCE_PAUSE_SECONDS / speed
        placed = [Placed(part, line.start, speed) for part, line in zip(parts, lines, strict=True)]
        _mix(placed, duration, target, ffmpeg)
        return lines
    finally:
        for part in parts:
            part.unlink(missing_ok=True)
