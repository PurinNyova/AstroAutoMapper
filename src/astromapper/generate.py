"""Inference: audio + tempo map -> Chart, window by window with grammar-masked sampling."""
from __future__ import annotations

import hashlib

import numpy as np
import torch

from . import tokens as T
from .features import audio_crop
from .model import Mapper

SLOTS = {"easy": 1, "basic": 2, "advanced": 3, "expert": 4, "master": 5, "remaster": 6}


class Ensemble:
    """Several Mappers sampled as one: next-token probabilities are averaged (returned as log-probs)."""

    def __init__(self, models, weights=None):
        self.models = models
        self.weights = weights and [w / sum(weights) for w in weights]
        self.max_len = min(m.max_len for m in models)
        self.inpaint = models[0].inpaint
        if any(m.inpaint != self.inpaint for m in models):
            raise ValueError("An inpainting model cannot be blended with a whole-song model")

    def parameters(self):
        return self.models[0].parameters()

    def encode(self, mel, phase):
        return [m.encode(mel, phase) for m in self.models]

    def decode(self, mems, x):
        p = torch.stack([m.decode(mem, x).float().softmax(-1) for m, mem in zip(self.models, mems)])
        p = sum(w * q for w, q in zip(self.weights, p)) if self.weights else p.mean(0)
        return p.clamp_min(1e-30).log()


def parse_blend(path) -> list[tuple[str, float | None]]:
    """"a.pt@35,b.pt@65" -> [("a.pt", 35), ("b.pt", 65)]; weights are optional but all or none."""
    parts = [(p, float(w)) if at else (w, None) for p, at, w in (x.rpartition("@") for x in str(path).split(","))]
    weights = [w for _, w in parts if w is not None]
    if weights and (len(weights) < len(parts) or min(weights) <= 0):
        raise ValueError("Give every blended model a weight above 0, or none of them")
    return parts


def recipe(path) -> dict:
    """What identifies a model choice later: files, blend percentages and content hashes."""
    parts = parse_blend(path)
    total = sum(w or 1 for _, w in parts)
    out = []
    for p, w in parts:
        with open(p, "rb") as f:
            out.append({"path": p, "weight": round(100 * (w or 1) / total, 2), "sha": hashlib.file_digest(f, "sha256").hexdigest()[:12]})
    return {"models": out}


def load_model(path, device="cuda", *, inpaint=False) -> Mapper:
    """inpaint=True is for section edits, which take either kind of checkpoint (see inpaint.fill)."""
    parts = parse_blend(path)
    if len(parts) > 1:   # "a.pt,b.pt" or "a.pt@35,b.pt@65" -> ensemble
        weights = [w for _, w in parts if w is not None]
        return Ensemble([load_model(p, device, inpaint=inpaint) for p, _ in parts], weights or None)
    path = parts[0][0]
    ck = torch.load(path, map_location="cpu", weights_only=True)
    if ck['cfg'].get('inpaint') and not inpaint:
        raise ValueError('An inpainting checkpoint only rewrites passages; use a whole-song checkpoint here')
    m = Mapper(ck["cfg"]["encoder"], **ck["cfg"].get("model", {}), weights=ck["model"])
    m.load_state_dict(ck["model"])
    m.inpaint = bool(ck["cfg"].get("inpaint"))
    return m.to(device).eval()


def segs_to_bpms(segs: list[tuple[float, float]]) -> list[tuple[float, float, float]]:
    """[(sec after first, bpm)] -> chart tempo map [(time, beat, bpm)], beats snapped to the 1/24 grid."""
    out, beat = [], 0.0
    for i, (t, bpm) in enumerate(segs):
        if i:
            pt, _, pbpm = out[-1]
            beat = round((out[-1][1] + (t - pt) * pbpm / 60) * T.TPB) / T.TPB
            t = pt + (beat - out[-1][1]) * 60 / pbpm
        out.append((max(t, 0.0) if i else 0.0, beat, bpm))
    return out


def max_repeat_bars(ev: dict[int, list[list[int]]], from_bar: int = 0) -> int:
    """Longest stretch (in bars) where every bar exactly repeats the bar 1, 2 or 4 bars earlier, counting only
    stretches that reach bar `from_bar` or later. Human charts: median 3, p90 6, p99 8."""
    bar = 4 * T.TPB
    bars: dict[int, set] = {}
    for k, notes in ev.items():
        bars.setdefault(k // bar, set()).add((k % bar, tuple(sorted(map(tuple, notes)))))
    if not bars:
        return 0
    B = [frozenset(bars.get(i, ())) for i in range(max(bars) + 1)]
    best = 0
    for p in (1, 2, 4):
        run = 0
        for i in range(p, len(B)):
            run = run + 1 if B[i] and B[i] == B[i - p] else 0
            if run and i >= from_bar:
                best = max(best, run + p)
    return best


def sample_window(model, mem, seq, g, last_t, temp, top_p, g_rng, stop_past=False):
    """stop_past: a wish to continue at or after last_t ends the passage, instead of being squeezed in before it."""
    device = g_rng.device
    gen = []
    for _ in range(model.max_len - len(seq) - 1):
        x = torch.tensor([seq + gen], device=device)
        with torch.autocast('cuda', dtype=torch.bfloat16, enabled=device.type == 'cuda'):
            logits = model.decode(mem, x)[0, -1].float()
        if stop_past:
            logits[T.EOS] = torch.cat([logits[T.EOS:T.EOS + 1], logits[T.T0 + last_t:T.T0 + T.W]]).logsumexp(0)
        allowed = g.mask()
        allowed[T.T0 + max(last_t, 0):T.T0 + T.W] = False
        if not allowed.any():
            raise ValueError('No legal continuation for this note group')
        logits[~torch.from_numpy(allowed).to(device)] = -float('inf')
        p = torch.softmax(logits / temp, -1)
        sp, si = p.sort(descending=True)
        sp = sp * (sp.cumsum(0) - sp < top_p)
        tok = int(si[torch.multinomial(sp / sp.sum(), 1, generator=g_rng)])
        g.step(tok)
        if tok == T.EOS:
            break
        gen.append(tok)
    return gen


@torch.no_grad()
def generate(model: Mapper, mel: torch.Tensor, bpms, first: float, slot: int, level: str, touch: bool,
             des: str | None = None, temperature: float = 0.9, top_p: float = 0.95, seed: int = 0,
             device: str = "cuda", max_repeat: int = 0, tries: int = 8, progress=None):
    """max_repeat > 0: resample a window (up to `tries` times, keeping the least repetitive) when it makes
    the chart repeat itself for more than max_repeat bars. 0 = off (identical to the original sampler).
    progress(done, total) is called after each window."""
    g_rng = torch.Generator(device=device).manual_seed(seed)
    dur_sec = mel.shape[1] / 100 - first
    end_tick = int(T.sec_to_beat(bpms, dur_sec) * T.TPB)
    ev: dict[int, list[list[int]]] = {}
    occ: dict[str, int] = {}
    pre = T.prefix(slot, level, des, touch)
    for w0 in range(0, max(end_tick, 1), T.W):
        m, ph = audio_crop(mel, bpms, first, w0)
        mem = model.encode(m[None].to(device).float(), torch.from_numpy(ph)[None].to(device))
        ctx = T.window_tokens(ev, w0 - T.W)[-384:] if w0 else []
        seq = pre + [T.SEP_CTX] + ctx + [T.SEP_GEN]
        last_t = min(T.W, end_tick - w0)
        best = None
        for attempt in range(tries if max_repeat > 0 else 1):
            temp = temperature + 0.1 * attempt   # retries get progressively more varied
            g = T.Grammar(touch=touch, occ=occ)
            gen = sample_window(model, mem, seq, g, last_t, temp, top_p, g_rng)
            if not g.done:   # ran out of length: drop the unfinished trailing note group
                while gen and not (T.T0 <= gen[-1] < T.T0 + T.W):
                    gen.pop()
                gen = gen[:-1] if gen else gen
                g = T.Grammar(touch=touch, occ=occ); g.valid(gen)
            cand = dict(ev)
            cand.update(T.decode_events(gen, w0))
            r = max_repeat_bars(cand, w0 // (4 * T.TPB)) if max_repeat > 0 else 0
            if best is None or r < best[0]:
                best = (r, cand, g)
            if r <= max_repeat:
                break
        _, ev, g = best
        occ = {k: v - T.W for k, v in g.occ.items() if v > T.W}
        if progress:
            progress(w0 // T.W + 1, -(-max(end_tick, 1) // T.W))
    return T.events_to_chart(sorted(ev.items()), bpms)
