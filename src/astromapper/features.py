"""Whisper-compatible 80-bin log-mel (16 kHz, n_fft 400, hop 160 = 10 ms), computed on GPU."""
from __future__ import annotations

import librosa
import numpy as np
import torch

SR, N_FFT, HOP, N_MELS = 16000, 400, 160, 80
FPS = SR / HOP
_fb = {}


def load_audio(path) -> np.ndarray:
    y, _ = librosa.load(str(path), sr=SR, mono=True)
    return y.astype(np.float32)


@torch.no_grad()
def log_mel(y: np.ndarray, device: str = "cuda") -> torch.Tensor:
    """[80, T] float16 on CPU, Whisper normalisation (log10, clamp to max-8, (x+4)/4) with per-song max."""
    if device not in _fb:
        _fb[device] = torch.from_numpy(librosa.filters.mel(sr=SR, n_fft=N_FFT, n_mels=N_MELS)).to(device)
    x = torch.from_numpy(y).to(device)
    st = torch.stft(x, N_FFT, HOP, window=torch.hann_window(N_FFT, device=device), return_complex=True)
    mel = _fb[device] @ st[..., :-1].abs() ** 2
    lg = mel.clamp(min=1e-10).log10()
    lg = torch.maximum(lg, lg.max() - 8.0)
    return ((lg + 4.0) / 4.0).half().cpu()


SILENCE = None  # padding value is the per-song minimum; callers use mel.min()
