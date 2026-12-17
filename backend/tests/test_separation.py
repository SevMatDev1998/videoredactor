import subprocess
from pathlib import Path

import numpy as np
import pytest

from app.audio import AudioExtractionError
from app.cleanup import probe_duration
from app.separation import MAX_GAIN, RATE, RoformerSeparator, Sound, raise_voice, split_sound
from app.tts import write_wav
from tests.conftest import MakeMedia, QuarterSeparator
from tests.test_api import FakeTranscriber, make_client, wait_for_status


def read_sound(path: Path) -> Sound:
    raw = subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-i", str(path)),
            *("-f", "f32le", "-ar", str(RATE), "-ac", "2", "-"),
        ],
        capture_output=True,
        check=True,
    ).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).T


def make_tone(path: Path, seconds: float) -> Path:
    tone = f"sine=frequency=440:sample_rate={RATE}:duration={seconds}"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", tone, str(path)], check=True
    )
    return path


@pytest.mark.parametrize("seconds", [0.5, 2.0, 2.9, 5.3])
def test_blocks_join_into_tracks_without_gaps(tmp_path: Path, seconds: float) -> None:
    source = make_tone(tmp_path / "tone.wav", seconds)
    voice, music = tmp_path / "voice.m4a", tmp_path / "music.m4a"
    steps: list[float] = []

    split_sound(
        source,
        voice,
        music,
        QuarterSeparator(),
        steps.append,
        block_seconds=2,
        overlap_seconds=0.5,
    )

    mix = read_sound(source)
    for track in (voice, music):
        sound = read_sound(track)[:, : mix.shape[1]]
        assert abs(sound.shape[1] - mix.shape[1]) < 2048
        inside = slice(2048, sound.shape[1] - 2048)
        share = sound[:, inside].std() / mix[:, inside].std()
        assert np.abs(sound[:, inside] - share * mix[:, inside]).max() < 0.02
    assert steps == sorted(steps)
    assert steps[-1] == pytest.approx(1, abs=0.01)


def test_file_without_sound_is_refused(tmp_path: Path, make_media: MakeMedia) -> None:
    with pytest.raises(AudioExtractionError):
        split_sound(
            make_media("mute.mp4", audio=False),
            tmp_path / "voice.m4a",
            tmp_path / "music.m4a",
            QuarterSeparator(),
            lambda _: None,
        )


def test_video_gives_both_tracks_and_a_video_without_music(
    tmp_path: Path, make_media: MakeMedia
) -> None:
    media = make_media("v.mp4", seconds=2)
    with make_client(tmp_path, FakeTranscriber([])) as client:
        created = client.post("/api/splits", files={"file": ("Talk.mp4", media.read_bytes())})
        assert created.status_code == 202
        job = wait_for_status(client, created.json()["id"], {"done", "failed"})
        assert job["status"] == "done", job["error"]
        assert job["kind"] == "split"
        assert job["download_mode"] == "video"

        saved = {}
        for name, url in (
            ("voice.m4a", "tracks/voice"),
            ("music.m4a", "tracks/music"),
            ("video.mp4", "video"),
        ):
            response = client.get(f"/api/jobs/{job['id']}/{url}")
            assert response.status_code == 200
            saved[name] = tmp_path / name
            saved[name].write_bytes(response.content)
        header = client.get(f"/api/jobs/{job['id']}/tracks/voice").headers["content-disposition"]
        assert "Talk-voice.m4a" in header

    loud = float(read_sound(media).std())
    assert float(read_sound(saved["voice.m4a"]).std()) > loud * 0.35
    assert float(read_sound(saved["music.m4a"]).std()) == pytest.approx(loud * 0.75, rel=0.1)
    assert float(read_sound(saved["video.mp4"]).std()) > loud * 0.35
    assert probe_duration(saved["video.mp4"]) == pytest.approx(2, abs=0.2)


def test_audio_file_gives_only_tracks(tmp_path: Path) -> None:
    tone = make_tone(tmp_path / "t.mp3", 1)
    with make_client(tmp_path, FakeTranscriber([])) as client:
        created = client.post("/api/splits", files={"file": ("t.mp3", tone.read_bytes())}).json()
        job = wait_for_status(client, created["id"], {"done", "failed"})
        assert (job["status"], job["download_mode"]) == ("done", "audio")
        assert client.get(f"/api/jobs/{job['id']}/tracks/music").status_code == 200
        assert client.get(f"/api/jobs/{job['id']}/video").status_code == 409


def test_failed_split_leaves_no_files(tmp_path: Path, make_media: MakeMedia) -> None:
    media = make_media("v.mp4")
    separator = QuarterSeparator(error=RuntimeError("out of memory"))
    with make_client(tmp_path, FakeTranscriber([]), separator=separator) as client:
        created = client.post("/api/splits", files={"file": ("v.mp4", media.read_bytes())}).json()
        job = wait_for_status(client, created["id"], {"done", "failed"})
        assert job["status"] == "failed"
        assert client.get(f"/api/jobs/{job['id']}/tracks/voice").status_code == 409
        assert not list((tmp_path / "work").glob("*.m4a"))


def test_other_jobs_have_no_tracks(tmp_path: Path, make_media: MakeMedia) -> None:
    media = make_media("v.mp4")
    with make_client(tmp_path, FakeTranscriber([])) as client:
        job = client.post("/api/jobs", files={"file": ("v.mp4", media.read_bytes())}).json()
        assert client.get(f"/api/jobs/{job['id']}/tracks/voice").status_code == 404
        assert client.post("/api/splits", files={"file": ("v.txt", b"x")}).status_code == 415


@pytest.mark.parametrize(("level", "gain"), [(-30, 1.0), (-20, 1.0), (0, 0.0)])
def test_quiet_voice_is_raised_and_loud_is_kept(tmp_path: Path, level: int, gain: float) -> None:
    time = np.arange(RATE * 4) / RATE
    wave = np.sin(2 * np.pi * 1000 * time) * 10 ** (level / 20) * 0.5
    source, target = tmp_path / "in.wav", tmp_path / "out.wav"
    write_wav(wave.astype(np.float32), RATE, source)

    raise_voice(source, target)

    before, after = read_sound(source), read_sound(target)
    assert after.shape == before.shape
    raised = 20 * np.log10(after.std() / before.std())
    assert (raised > 3) if gain else (abs(raised) < 1)
    assert raised <= MAX_GAIN + 0.1
    assert np.abs(after).max() <= 0.92


def test_silence_does_not_load_the_model() -> None:
    silence = np.zeros((2, RATE), np.float32)
    assert not RoformerSeparator().voice(silence).any()


@pytest.mark.slow
def test_real_model_keeps_a_tone_out_of_the_voice() -> None:
    wave = 0.3 * np.sin(2 * np.pi * 220 * np.arange(RATE * 8) / RATE)
    mix = np.stack([wave, wave]).astype(np.float32)
    assert RoformerSeparator().voice(mix).std() < mix.std() * 0.2
