import sys

import librosa
import numpy as np
import torch
import torchaudio

_load = librosa.load
_resample = librosa.resample


def _load_float32(*args, **kwargs):
    audio, rate = _load(*args, **kwargs)
    return audio.astype(np.float32), rate


def _resample_float32(*args, **kwargs):
    return _resample(*args, **kwargs).astype(np.float32)


librosa.load = _load_float32
librosa.resample = _resample_float32

from chatterbox.tts_turbo import ChatterboxTurboTTS  # noqa: E402
from sentences import split_text  # noqa: E402

PAUSE_SECONDS = 0.25


def pick_device() -> str:
    if torch.backends.mps.is_available():
        return "mps"
    return "cuda" if torch.cuda.is_available() else "cpu"


def main() -> None:
    text, reference, target = sys.argv[1:4]
    model = ChatterboxTurboTTS.from_pretrained(device=pick_device())
    pause = torch.zeros(1, int(model.sr * PAUSE_SECONDS))
    parts = []
    for chunk in split_text(text):
        with torch.inference_mode():
            parts.append(model.generate(chunk, audio_prompt_path=reference).cpu())
        parts.append(pause)
    torchaudio.save(target, torch.cat(parts[:-1], dim=1), model.sr)


if __name__ == "__main__":
    main()
