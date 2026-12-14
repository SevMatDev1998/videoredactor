import subprocess
import wave
from pathlib import Path
from typing import NamedTuple

from app.schemas import Voice
from app.tts import Speaker, SpeechError

MAX_SPEED = 1.5
SAMPLE_RATE = 24000
TRIM_SILENCE = (
    "silenceremove=start_periods=1:start_threshold=-50dB,areverse,"
    "silenceremove=start_periods=1:start_threshold=-50dB,areverse"
)


class Line(NamedTuple):
    start: float
    end: float
    text: str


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


def _speak_trimmed(speaker: Speaker, line: Line, voice: Voice, target: Path, ffmpeg: str) -> None:
    raw = target.with_suffix(".raw.wav")
    try:
        speaker.speak(line.text, voice, raw)
        args = ["-i", str(raw), "-af", TRIM_SILENCE, "-ac", "1", "-ar", str(SAMPLE_RATE)]
        _ffmpeg([*args, "-c:a", "pcm_s16le", str(target)], ffmpeg)
    finally:
        raw.unlink(missing_ok=True)


def dub(
    lines: list[Line],
    duration: float,
    speaker: Speaker,
    voice: Voice,
    target: Path,
    ffmpeg: str = "ffmpeg",
) -> None:
    parts = [target.with_name(f"{target.stem}.{index}.wav") for index in range(len(lines))]
    try:
        inputs: list[str] = []
        filters: list[str] = []
        for index, (line, part) in enumerate(zip(lines, parts, strict=True)):
            _speak_trimmed(speaker, line, voice, part, ffmpeg)
            following = lines[index + 1].start if index + 1 < len(lines) else duration
            speed = speed_for(_seconds(part), following - line.start)
            delay = round(line.start * 1000)
            inputs += ["-i", str(part)]
            filters.append(f"[{index}:a]atempo={speed:.3f},adelay={delay}:all=1[s{index}]")
        silence = f"anullsrc=r={SAMPLE_RATE}:cl=mono"
        inputs += ["-f", "lavfi", "-t", f"{duration:.3f}", "-i", silence]
        mixed = "".join(f"[s{index}]" for index in range(len(lines)))
        filters.append(
            f"[{len(lines)}:a]{mixed}amix=inputs={len(lines) + 1}:duration=first:normalize=0[a]"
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
    finally:
        for part in parts:
            part.unlink(missing_ok=True)
