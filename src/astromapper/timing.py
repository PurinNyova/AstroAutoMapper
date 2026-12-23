"""M1 timing: Beat This! (GPU) beats/downbeats -> BPM segments + &first.

Output timing = list of (time_sec, bpm) segments and `first` (seconds of audio where chart beat 0 sits,
always a downbeat). Charts are written relative to `first`, matching simai's &first semantics.
"""
from __future__ import annotations

import numpy as np
import torch

_model = None


def beats(audio_path: str, device: str | None = None):
    global _model
    if _model is None:
        from beat_this.inference import File2Beats
        _model = File2Beats(checkpoint_path="final0", device=device or ("cuda" if torch.cuda.is_available() else "cpu"),
                            dbn=False)
    b, d = _model(audio_path)
    return np.asarray(b, float), np.asarray(d, float)


def _grid_fit(bb: np.ndarray) -> tuple[float, float, float]:
    """Best constant grid for beat times bb by phase coherence R = |mean exp(2πi·t/T)|, searching BPM within
    ±8% of the median-IBI tempo (avoids octave errors). Robust to missing/extra beats and 50 fps quantization.
    Returns (bpm, phase_sec, R)."""
    bpm0 = 60.0 / float(np.median(np.diff(bb)))
    cand = np.arange(bpm0 * 0.92, bpm0 * 1.08, 0.01)
    z = np.exp(2j * np.pi * bb[None, :] * cand[:, None] / 60).mean(1)
    R = np.abs(z)
    i = int(R.argmax())
    bpm, best = float(cand[i]), float(R[i])
    near = [j for j in range(len(cand)) if abs(cand[j] - round(cand[j])) < 0.005]
    if near:  # corpus BPMs are overwhelmingly integers: take the best integer if nearly as coherent
        j = max(near, key=lambda j: R[j])
        if R[j] >= 0.97 * best:
            i, bpm = j, float(round(cand[j]))
    zi = np.exp(2j * np.pi * bb * bpm / 60).mean()
    phase = (np.angle(zi) / (2 * np.pi)) * 60 / bpm
    return bpm, float(phase % (60 / bpm)), float(np.abs(zi))


def fit_tempo(b: np.ndarray, d: np.ndarray, min_r: float = 0.85, min_beats: int = 32):
    """Piecewise-constant BPM. One global grid if it is coherent (R >= min_r); otherwise greedily grow
    segments while their own grid stays coherent, then merge neighbours with equal BPM.
    Returns (segments [(t, bpm)], first)."""
    if len(b) < 8:
        return [(0.0, 120.0)], 0.0
    bpm, ph, R = _grid_fit(b)
    if R >= min_r:
        segs = [(0, len(b))]
    else:
        segs, s = [], 0
        while s < len(b):
            e = min(len(b), s + min_beats)
            while e < len(b) and _grid_fit(b[s:min(len(b), e + 8)])[2] >= min_r:
                e = min(len(b), e + 8)
            if len(b) - e < min_beats // 2:
                e = len(b)
            segs.append((s, e)); s = e
    out = []
    for s, e in segs:
        bpm, ph, _ = _grid_fit(b[s:e])
        T = 60.0 / bpm
        t = ph + np.round((b[s] - ph) / T) * T  # grid point nearest the segment's first beat
        if out and out[-1][1] == bpm:
            continue
        out.append((float(t), bpm))
    # make each segment span a whole number of its own beats so the next segment starts on the chart's beat grid
    # (otherwise every later section is offset by the fractional remainder); costs a non-integer BPM per changed segment
    for j in range(len(out) - 1):
        (t0, bpm), t1 = out[j], out[j + 1][0]
        n = max(1, round((t1 - t0) * bpm / 60))
        out[j] = (t0, round(60 * n / (t1 - t0), 3))
    # first = a downbeat on the first segment's grid, moved back by whole bars to [0, bar)
    phase0, bpm0 = out[0]
    T0 = 60.0 / bpm0
    d0 = d[0] if len(d) else phase0
    d0 = phase0 + round((d0 - phase0) / T0) * T0   # snap downbeat onto the grid
    first = d0 - np.floor(d0 / (4 * T0)) * 4 * T0
    return [(0.0 if j == 0 else t - first, bpm) for j, (t, bpm) in enumerate(out)], float(first)


def estimate(audio_path: str):
    b, d = beats(audio_path)
    return fit_tempo(b, d)


def chart_beat_times(bpms: list[tuple[float, float, float]], first: float, t_end: float) -> np.ndarray:
    """Quarter-note beat times (audio seconds) implied by a parsed chart's tempo map."""
    out = []
    for i, (t, bt, bpm) in enumerate(bpms):
        t_stop = bpms[i + 1][0] if i + 1 < len(bpms) else t_end
        k0 = np.ceil(bt - 1e-6)
        tt = t + (k0 - bt) * 60 / bpm
        while tt < t_stop - 1e-6:
            out.append(first + tt); tt += 60 / bpm
    return np.array(out)


def beat_f1(est: np.ndarray, ref: np.ndarray, tol: float = 0.07) -> float:
    if len(est) == 0 or len(ref) == 0:
        return 0.0
    used, hit = set(), 0
    for e in est:
        j = int(np.argmin(np.abs(ref - e)))
        if abs(ref[j] - e) <= tol and j not in used:
            used.add(j); hit += 1
    p, r = hit / len(est), hit / len(ref)
    return 0.0 if hit == 0 else 2 * p * r / (p + r)
