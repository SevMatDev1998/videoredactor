import re
import subprocess
import threading
from pathlib import Path
from typing import IO, Any, Protocol

import numpy as np
import numpy.typing as npt

from app.audio import AudioExtractionError
from app.cleanup import probe_duration
from app.inpaint import pick_device
from app.transcription import ProgressCallback

Sound = npt.NDArray[np.float32]

RATE = 44100
CHANNELS = 2
FRAME_BYTES = CHANNELS * 4
BLOCK_SECONDS = 60
OVERLAP_SECONDS = 2
WINDOW = 8 * RATE
TARGET_LOUDNESS = -16.0
MAX_GAIN = 15.0
PEAK_LIMIT = 0.9
SPLIT_ERROR_MESSAGE = "Не удалось разделить звук"
MODEL_REPO = "KimberleyJSN/melbandroformer"
MODEL_FILE = "MelBandRoformer.ckpt"
MODEL_REVISION = "ac9b0614ab3cd7f77219e18ba494dfd93956c348"
MODEL_SHAPE: dict[str, int | bool] = {
    "dim": 384,
    "depth": 6,
    "stereo": True,
    "num_stems": 1,
    "time_transformer_depth": 1,
    "freq_transformer_depth": 1,
    "num_bands": 60,
    "dim_head": 64,
    "heads": 8,
    "dim_freqs_in": 1025,
    "sample_rate": RATE,
    "stft_n_fft": 2048,
    "stft_hop_length": 441,
    "stft_win_length": 2048,
    "mask_estimator_depth": 2,
}
QUIET = 1e-5
RAW_SOUND = ("-f", "f32le", "-ar", str(RATE), "-ac", str(CHANNELS))


class VoiceSeparator(Protocol):
    def voice(self, mix: Sound) -> Sound: ...


def _read(stream: IO[bytes], frames: int) -> Sound:
    data = stream.read(frames * FRAME_BYTES)
    whole = len(data) // FRAME_BYTES * FRAME_BYTES
    return np.frombuffer(data[:whole], np.float32).reshape(-1, CHANNELS).T


def _codec(target: Path) -> tuple[str, ...]:
    if target.suffix == ".m4a":
        return ("-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart")
    return ()


def _encoder(target: Path, ffmpeg: str) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [
            *(ffmpeg, "-v", "error", "-y", *RAW_SOUND, "-i", "-"),
            *(*_codec(target), str(target)),
        ],
        stdin=subprocess.PIPE,
    )


def _write(encoder: subprocess.Popen[bytes], sound: Sound) -> None:
    assert encoder.stdin is not None
    encoder.stdin.write(sound.T.astype(np.float32).tobytes())


def split_sound(
    source: Path,
    voice_track: Path,
    music_track: Path | None,
    separator: VoiceSeparator,
    progress: ProgressCallback,
    ffmpeg: str = "ffmpeg",
    block_seconds: float = BLOCK_SECONDS,
    overlap_seconds: float = OVERLAP_SECONDS,
) -> None:
    total = max(1.0, probe_duration(source) * RATE)
    overlap = round(overlap_seconds * RATE)
    step = round(block_seconds * RATE) - overlap
    fade_in = np.linspace(0, 1, overlap, dtype=np.float32)
    decoder = subprocess.Popen(
        [
            *(ffmpeg, "-nostdin", "-v", "error", "-i", str(source), "-map", "0:a:0"),
            *("-af", "aresample=async=1:first_pts=0", *RAW_SOUND, "-"),
        ],
        stdout=subprocess.PIPE,
    )
    assert decoder.stdout is not None
    raw_voice = voice_track.with_suffix(".raw.flac")
    encoders = [_encoder(track, ffmpeg) for track in (raw_voice, music_track) if track]
    done = 0
    try:
        mix = _read(decoder.stdout, step + overlap)
        previous: Sound | None = None
        while mix.shape[1]:
            fresh = _read(decoder.stdout, step)
            voice = separator.voice(mix)
            if previous is not None:
                voice = voice.copy()
                voice[:, :overlap] = previous * (1 - fade_in) + voice[:, :overlap] * fade_in
            ready = mix.shape[1] - (overlap if fresh.shape[1] else 0)
            parts = (voice[:, :ready], mix[:, :ready] - voice[:, :ready])
            for encoder, part in zip(encoders, parts, strict=False):
                _write(encoder, part)
            done += ready
            progress(min(done / total, 1.0))
            if not fresh.shape[1]:
                break
            previous = voice[:, ready:]
            mix = np.concatenate([mix[:, ready:], fresh], axis=1)
    finally:
        decoder.stdout.close()
        decoder.wait()
        for encoder in encoders:
            assert encoder.stdin is not None
            encoder.stdin.close()
            encoder.wait()
    try:
        if not done or decoder.returncode or any(encoder.returncode for encoder in encoders):
            raise AudioExtractionError(SPLIT_ERROR_MESSAGE)
        raise_voice(raw_voice, voice_track, ffmpeg)
    finally:
        raw_voice.unlink(missing_ok=True)


def _loudness(sound: Path, ffmpeg: str) -> float:
    report = subprocess.run(
        [
            *(ffmpeg, "-nostdin", "-hide_banner", "-nostats", "-i", str(sound)),
            *("-af", "ebur128", "-f", "null", "-"),
        ],
        capture_output=True,
        text=True,
    ).stderr
    found = re.findall(r"I:\s+(-?[\d.]+) LUFS", report)
    return float(found[-1]) if found else TARGET_LOUDNESS


def raise_voice(sound: Path, target: Path, ffmpeg: str = "ffmpeg") -> None:
    gain = min(max(TARGET_LOUDNESS - _loudness(sound, ffmpeg), 0.0), MAX_GAIN)
    result = subprocess.run(
        [
            *(ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(sound)),
            *("-af", f"volume={gain}dB,alimiter=limit={PEAK_LIMIT}:level=false:latency=true"),
            *("-ar", str(RATE), *_codec(target), str(target)),
        ]
    )
    if result.returncode:
        raise AudioExtractionError(SPLIT_ERROR_MESSAGE)


class RoformerSeparator:
    def __init__(self) -> None:
        self._model: Any = None
        self._device = "cpu"
        self._lock = threading.Lock()

    def voice(self, mix: Sound) -> Sound:
        import torch

        if float(mix.std()) < QUIET:
            return np.zeros_like(mix)
        model = self.load()
        length = mix.shape[1]
        hop = WINDOW // 2
        window = np.hanning(WINDOW + 2)[1:-1].astype(np.float32)
        padded = np.pad(mix, ((0, 0), (hop, WINDOW + hop)))
        total = np.zeros_like(padded)
        weight = np.zeros(padded.shape[1], np.float32)
        with torch.inference_mode():
            for start in range(0, length + hop, hop):
                piece = torch.from_numpy(padded[:, start : start + WINDOW])[None]
                voice = model(piece.to(self._device)).reshape(CHANNELS, -1).cpu().numpy()
                total[:, start : start + WINDOW] += voice * window
                weight[start : start + WINDOW] += window
        return np.asarray((total / np.maximum(weight, QUIET))[:, hop : hop + length], np.float32)

    def load(self) -> Any:
        with self._lock:
            if self._model is None:
                import torch
                from bs_roformer import MelBandRoformer
                from huggingface_hub import hf_hub_download

                weights = torch.load(
                    hf_hub_download(MODEL_REPO, MODEL_FILE, revision=MODEL_REVISION),
                    map_location="cpu",
                    weights_only=True,
                )
                model = MelBandRoformer(**MODEL_SHAPE)
                model.load_state_dict(weights)
                self._device = pick_device()
                self._model = model.eval().to(self._device)
            return self._model
