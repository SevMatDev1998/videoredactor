import sys
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from app.config import Settings
from app.tts import (
    CHATTERBOX_DONE,
    CHATTERBOX_SCRIPT,
    KokoroEngine,
    LocalSpeaker,
    Phrase,
    SpeechError,
    chatterbox_command,
    pad_audio,
    run_command,
    write_wav,
)


def tone(target: Path, seconds: float = 1.0, rate: int = 24000) -> None:
    samples = np.sin(np.linspace(0, 880 * np.pi * seconds, int(rate * seconds)))
    write_wav((samples * 0.3).astype(np.float32), rate, target)


def duration(path: Path) -> float:
    with wave.open(str(path), "rb") as wav:
        return wav.getnframes() / wav.getframerate()


def settings(tmp_path: Path) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        voice_cache_dir=tmp_path / "voices",
        chatterbox_python=Path("/opt/tts/chatterbox/python"),
    )


def test_write_wav_stores_16_bit_mono(tmp_path: Path) -> None:
    target = tmp_path / "a.wav"
    write_wav(np.array([0, 0.5, -1.5], dtype=np.float32), 24000, target)
    with wave.open(str(target), "rb") as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, 24000)
        frames = np.frombuffer(wav.readframes(3), dtype=np.int16).tolist()
    assert frames == [0, 16383, -32767]


def test_pad_audio_adds_silence_around_speech(tmp_path: Path) -> None:
    raw = tmp_path / "raw.wav"
    tone(raw)
    target = tmp_path / "out.wav"
    pad_audio(raw, target)
    assert duration(target) == pytest.approx(2.5, abs=0.05)


def test_pad_audio_reports_broken_audio(tmp_path: Path) -> None:
    raw = tmp_path / "raw.wav"
    raw.write_bytes(b"not audio")
    with pytest.raises(SpeechError, match="Не удалось озвучить текст"):
        pad_audio(raw, tmp_path / "out.wav")


def test_run_command_reports_missing_program() -> None:
    with pytest.raises(SpeechError, match="Не найдена программа озвучки: /missing/python"):
        run_command(["/missing/python", "say.py"])


def test_run_command_reports_last_error_line(tmp_path: Path) -> None:
    script = tmp_path / "fail.sh"
    script.write_text("#!/bin/sh\necho first >&2\necho 'model exploded' >&2\nexit 3\n")
    script.chmod(0o755)
    with pytest.raises(SpeechError, match="model exploded"):
        run_command([str(script)])


def test_chatterbox_command(tmp_path: Path) -> None:
    command = chatterbox_command(
        settings(tmp_path), Path("ref.wav"), [Phrase("Hi.", Path("out.wav"))]
    )
    assert command == [
        "/opt/tts/chatterbox/python",
        str(CHATTERBOX_SCRIPT),
        "ref.wav",
        "Hi.",
        "out.wav",
    ]
    assert CHATTERBOX_DONE in CHATTERBOX_SCRIPT.read_text()


class FakeKokoro:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def render(self, text: str, name: str, target: Path) -> None:
        self.calls.append((text, name))
        tone(target)


class FakeRunner:
    def __init__(self) -> None:
        self.commands: list[list[str]] = []

    def __call__(
        self, command: list[str], on_line: Callable[[str], None] = lambda _: None, /
    ) -> None:
        self.commands.append(command)
        tone(Path(command[-1]))


def test_local_speaker_uses_kokoro_directly(tmp_path: Path) -> None:
    kokoro, runner = FakeKokoro(), FakeRunner()
    speaker = LocalSpeaker(settings(tmp_path), kokoro, runner)
    target = tmp_path / "out.wav"

    speaker.speak("Hello.", "kokoro-male", target)

    assert kokoro.calls == [("Hello.", "am_michael")]
    assert runner.commands == []
    assert duration(target) == pytest.approx(2.5, abs=0.05)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.wav"]


def test_local_speaker_clones_kokoro_reference_for_chatterbox_once(tmp_path: Path) -> None:
    kokoro, runner = FakeKokoro(), FakeRunner()
    speaker = LocalSpeaker(settings(tmp_path), kokoro, runner)

    speaker.speak("One.", "chatterbox-female", tmp_path / "a.wav")
    speaker.speak("Two.", "chatterbox-female", tmp_path / "b.wav")

    reference = tmp_path / "voices" / "reference-af_heart.wav"
    assert [name for _, name in kokoro.calls] == ["af_heart"]
    assert [c[2:4] for c in runner.commands] == [[str(reference), "One."], [str(reference), "Two."]]
    assert reference.is_file()
    assert duration(tmp_path / "b.wav") == pytest.approx(2.5, abs=0.05)


def test_kokoro_reports_missing_model(tmp_path: Path) -> None:
    config = Settings(_env_file=None, tts_model=tmp_path / "missing.onnx")  # type: ignore[call-arg]
    with pytest.raises(SpeechError, match="Модель озвучки не найдена"):
        KokoroEngine(config).render("Hello", "af_heart", tmp_path / "a.wav")


@pytest.mark.slow
def test_kokoro_speaks_english(tmp_path: Path) -> None:
    target = tmp_path / "a.wav"
    LocalSpeaker(Settings(_env_file=None)).speak("Hello there, friend.", "kokoro-male", target)  # type: ignore[call-arg]
    assert duration(target) > 2


def test_local_speaker_loads_chatterbox_once_for_many_lines(tmp_path: Path) -> None:
    commands: list[list[str]] = []
    progress: list[float] = []

    def run(command: list[str], on_line: Callable[[str], None] = lambda _: None, /) -> None:
        commands.append(command)
        for target in command[4::2]:
            tone(Path(target))
            on_line("some library noise")
            on_line(CHATTERBOX_DONE)

    speaker = LocalSpeaker(settings(tmp_path), FakeKokoro(), run)
    lines = [Phrase("One.", tmp_path / "a.wav"), Phrase("Two.", tmp_path / "b.wav")]

    speaker.speak_all(lines, "chatterbox-female", progress.append)

    [command] = commands
    assert command[3::2] == ["One.", "Two."]
    assert progress == [0.5, 1.0]
    assert duration(tmp_path / "b.wav") == pytest.approx(2.5, abs=0.05)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.wav", "b.wav", "voices"]


def test_local_speaker_reports_progress_for_kokoro(tmp_path: Path) -> None:
    progress: list[float] = []
    speaker = LocalSpeaker(settings(tmp_path), FakeKokoro(), FakeRunner())
    lines = [Phrase("One.", tmp_path / "a.wav"), Phrase("Two.", tmp_path / "b.wav")]
    speaker.speak_all(lines, "kokoro-male", progress.append)
    assert progress == [0.5, 1.0]


def test_run_command_passes_output_lines() -> None:
    seen: list[str] = []
    run_command([sys.executable, "-c", "print('one'); print('two')"], seen.append)
    assert seen == ["one", "two"]
