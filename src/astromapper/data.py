"""Training windows from cache/: (mel crop, beat-phase features, token sequence, loss mask)."""
from __future__ import annotations

import hashlib
import random
from collections import defaultdict

import numpy as np
import torch

from . import tokens as T
from .features import CTX_MAX, audio_crop
from .inpaint import prompt

SEQ_MAX = 1024


def group_audio_splits(charts, audio_paths):
    """Keep identical tracks together. Never move old training audio into an evaluation split."""
    by_size = defaultdict(list)
    for sid, path in audio_paths.items():
        by_size[path.stat().st_size].append(sid)
    splits = {c['sid']: c['split'] for c in charts}
    for ids in by_size.values():
        if len(ids) == 1:
            continue
        by_hash = defaultdict(list)
        for sid in ids:
            with audio_paths[sid].open('rb') as f:
                by_hash[hashlib.file_digest(f, 'sha256').digest()].append(sid)
        for group in by_hash.values():
            split = min((splits[s] for s in group), key=('train', 'val', 'test').index)
            for sid in group:
                splits[sid] = split
    for c in charts:
        c['split'] = splits[c['sid']]


def sequence(c: dict, w0: int, rm, drop_cond: bool):
    lv, des = c["level"], c["des"]
    if drop_cond:
        if random.random() < 0.1: lv = None
        if random.random() < 0.2: des = None
    pre = T.prefix(c["slot"], lv, des, c["touch"])
    ctx = T.window_tokens(c["events"], w0 - T.W, rm)[-CTX_MAX:] if w0 > 0 else []
    gen = T.window_tokens(c["events"], w0, rm) + [T.EOS]
    head = pre + [T.SEP_CTX] + ctx + [T.SEP_GEN]
    seq = (head + gen)[:SEQ_MAX + 1]
    lm = [0] * (len(head) - 1) + [1] * (len(seq) - len(head))   # predict gen tokens (target = seq[1:])
    return seq, lm


class Windows:
    def __init__(self, charts, mels: dict, split: str, train: bool):
        self.c = [c for c in charts if c["split"] == split and c["slot"] <= 6 and c["sid"] in mels and c["events"]]
        self.mels, self.train = mels, train
        self.items = [(i, w) for i, c in enumerate(self.c) for w in range(0, max(c["events"]) + 1, T.W)]

    def __len__(self):
        return len(self.items)

    def get(self, idx):
        i, w0 = self.items[idx]
        c = self.c[i]
        if self.train:   # random measure-aligned shift within the window for variety
            w0 = max(0, w0 + random.randrange(0, T.W, 4 * T.TPB) - (T.W // 2 if w0 else 0))
            w0 -= w0 % (4 * T.TPB)
            rm = T.remap_table(random.randrange(8), random.random() < 0.5)
        else:
            rm = None
        mel, ph = audio_crop(self.mels[c["sid"]], c["bpms"], c["first"], w0)
        seq, lm = sequence(c, w0, rm, self.train)
        return mel, ph, seq, lm

    def batch(self, idxs):
        items = [self.get(i) for i in idxs]
        L = max(len(s) for _, _, s, _ in items)
        toks = torch.full((len(items), L), T.PAD, dtype=torch.long)
        lmask = torch.zeros((len(items), L - 1), dtype=torch.bool)
        for j, (_, _, s, lm) in enumerate(items):
            toks[j, :len(s)] = torch.tensor(s)
            lmask[j, :len(lm)] = torch.tensor(lm, dtype=torch.bool)
        mel = torch.stack([m for m, _, _, _ in items])
        ph = torch.from_numpy(np.stack([p for _, p, _, _ in items]))
        return mel, ph, toks, lmask


class GapWindows(Windows):
    def get(self, idx):
        i, w0 = self.items[idx]
        c = self.c[i]
        rng = random if self.train else random.Random(idx)
        length = rng.choice([1, 2, 4, 8, 12, 16, rng.randint(1, 16)]) * T.TPB
        last_beat = min(T.W_BEATS - 1, (max(c['events']) - w0) // T.TPB)
        start = w0 + rng.randint(0, last_beat) * T.TPB
        end = start + length
        rm = T.remap_table(rng.randrange(8), rng.random() < 0.5) if self.train else None
        prefix = T.prefix(c['slot'], c['level'], None, c['touch'])
        head = prompt(c['events'], start, end, prefix, rm)
        gap = {t: notes for t, notes in c['events'].items() if start <= t < end}
        target = T.window_tokens(gap, start, rm) + [T.EOS]
        seq = (head + target)[:SEQ_MAX + 1]
        mask = [0] * (len(head) - 1) + [1] * (len(seq) - len(head))
        mel, phase = audio_crop(self.mels[c['sid']], c['bpms'], c['first'], start)
        return mel, phase, seq, mask
