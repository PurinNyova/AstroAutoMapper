"""Whisper-compatible 80-bin log-mel (16 kHz, n_fft 400, hop 160 = 10 ms), computed on GPU."""
from __future__ import annotations

import librosa
import numpy as np
import torch

from . import tokens as T

SR, N_FFT, HOP, N_MELS = 16000, 400, 160, 80
FPS = SR / HOP
AUDIO_FRAMES = 2000      # 20 s from 2 beats before the window
# shortcut: fixed 20 s audio crop truncates the window tail below 54 BPM; upgrade to a BPM-adaptive crop if needed
PRE_BEATS = 2
CTX_MAX = 384            # context tokens a prompt may hold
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


def phase_features(bpms, first: float, w0_beat: float, n: int, start_sec: float) -> np.ndarray:
    """Per mel frame: sin/cos beat phase, sin/cos measure phase, beat offset from window start / 16."""
    t = start_sec + np.arange(n) / FPS - first
    b = np.array([T.sec_to_beat(bpms, x) for x in t[::10]]).repeat(10)[:n]   # tempo map is piecewise linear
    out = np.stack([np.sin(2 * np.pi * b), np.cos(2 * np.pi * b), np.sin(np.pi * b / 2), np.cos(np.pi * b / 2),
                    np.clip((b - w0_beat) / T.W_BEATS, -1, 2)], 1)
    return out.astype(np.float32)


def audio_crop(mel: torch.Tensor, bpms, first: float, w0: int):
    w0_beat = w0 / T.TPB
    s0 = T.beat_to_sec(bpms, w0_beat - PRE_BEATS) + first
    f0 = int(round(s0 * FPS))
    pad_val = float(mel.min())
    crop = torch.full((80, AUDIO_FRAMES), pad_val, dtype=mel.dtype)
    a, b = max(f0, 0), min(f0 + AUDIO_FRAMES, mel.shape[1])
    if b > a:
        crop[:, a - f0:b - f0] = mel[:, a:b]
    return crop, phase_features(bpms, first, w0_beat, AUDIO_FRAMES, f0 / FPS)
