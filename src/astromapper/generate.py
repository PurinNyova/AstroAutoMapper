"""Inference: audio + tempo map -> Chart, window by window with grammar-masked sampling."""
from __future__ import annotations

import numpy as np
import torch

from . import tokens as T
from .data import audio_crop
from .model import Mapper

SLOTS = {"easy": 1, "basic": 2, "advanced": 3, "expert": 4, "master": 5, "remaster": 6}


def load_model(path, device="cuda") -> Mapper:
    ck = torch.load(path, map_location="cpu", weights_only=False)
    m = Mapper(ck["cfg"]["encoder"], **ck["cfg"].get("model", {}))
    m.load_state_dict(ck["model"])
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


@torch.no_grad()
def generate(model: Mapper, mel: torch.Tensor, bpms, first: float, slot: int, level: str, touch: bool,
             des: str | None = None, temperature: float = 0.9, top_p: float = 0.95, seed: int = 0,
             device: str = "cuda"):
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
        g = T.Grammar(touch=touch, occ=occ)
        last_t = min(T.W, end_tick - w0)
        gen = []
        for _ in range(model.max_len - len(seq) - 1):
            x = torch.tensor([seq + gen], device=device)
            with torch.autocast("cuda", dtype=torch.bfloat16):
                logits = model.decode(mem, x)[0, -1].float()
            allowed = g.mask()
            allowed[T.T0 + max(last_t, 0):T.T0 + T.W] = False   # nothing after the audio ends
            logits[~torch.from_numpy(allowed).to(device)] = -float("inf")
            p = torch.softmax(logits / temperature, -1)
            sp, si = p.sort(descending=True)
            keep = sp.cumsum(0) - sp < top_p
            sp = sp * keep
            tok = int(si[torch.multinomial(sp / sp.sum(), 1, generator=g_rng)])
            g.step(tok)
            if tok == T.EOS:
                break
            gen.append(tok)
        if not g.done:   # ran out of length: drop the unfinished trailing note group
            while gen and not (T.T0 <= gen[-1] < T.T0 + T.W):
                gen.pop()
            gen = gen[:-1] if gen else gen
            g = T.Grammar(touch=touch, occ=occ); g.valid(gen)
        for k, notes in T.decode_events(gen, w0):
            ev[k] = notes
        occ = {k: v - T.W for k, v in g.occ.items() if v > T.W}
    return T.events_to_chart(sorted(ev.items()), bpms)
