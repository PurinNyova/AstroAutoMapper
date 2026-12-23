"""Training-only contrasts: a human window with one short tap subpattern displaced, same rhythm (docs: HANDOFF.md)."""
from __future__ import annotations

import random

from . import tokens as T

MAX_GAP = T.TPB // 2     # taps at most half a beat apart belong to one passage
MIN_RUN = 5
AFTER = 3                # also score this many taps after the edit, including the exit transition


def _busy(events) -> list[tuple[int, int]]:
    """(start, end) ticks of holds and slides; slides include their one-beat delay."""
    out = []
    for k, notes in events:
        for t in notes:
            ends = [T._ticks(a, b) for a, b in zip(t, t[1:]) if T.DB0 <= a < T.DF0 <= b]
            if ends:
                out.append((k, k + max(ends) + (T.TPB if t[0] == T.ID["STAR"] else 0)))
    return out


def tap_runs(seq: list[int]) -> list[list[int]]:
    """Index lists (into seq) of position tokens for passages of single button taps with no hold/slide active."""
    c, g = seq.index(T.SEP_CTX) + 1, seq.index(T.SEP_GEN) + 1
    # shortcut: holds started before the context window are unseen, read c["events"] if >16-beat holds matter
    busy = _busy(T.decode_events(seq[c:g - 1], -T.W) + T.decode_events(seq[g:], 0))
    starts = [i for i in range(g, len(seq)) if T.T0 <= seq[i] < T.T0 + T.W]
    if seq[-1] != T.EOS:     # truncated: the last group may be incomplete
        starts = starts[:-1]
    runs, cur, prev = [], [], None
    for i, j in zip(starts, starts[1:] + [len(seq)]):
        k = seq[i] - T.T0
        ok = seq[i + 1] == T.ID["TAP"] and T.EACH not in seq[i:j] and not any(s <= k <= e for s, e in busy)
        if cur and (not ok or k - prev > MAX_GAP):
            runs.append(cur); cur = []
        if ok:
            cur.append(i + 2); prev = k
    runs.append(cur)
    return [r for r in runs if len(r) >= MIN_RUN]


def disrupt(seq: list[int], rng: random.Random):
    """(edited copy, indices of the position tokens to score) or None if no clean edit exists."""
    runs = tap_runs(seq)
    if not runs:
        return None
    for _ in range(8):
        run = rng.choice(runs)
        n = len(run)
        old = [seq[i] - T.P0 for i in run]
        new = list(old)
        if rng.random() < 0.5:
            m = rng.randint(1, min(4, n - 3))
            a = rng.randint(1, n - 1 - m)
            r = rng.choice([1, 2, 3, 4, 5, 6, 7])
            new[a:a + m] = [(p + r) % 8 for p in old[a:a + m]]
            last = a + m - 1
        else:
            a = rng.randint(1, n - 3)
            last = min(a + rng.randint(1, 2), n - 2)
            new[a], new[last] = old[last], old[a]
        d0 = [(y - x) % 8 for x, y in zip(old, old[1:])]
        d1 = [(y - x) % 8 for x, y in zip(new, new[1:])]
        if d1 == d0 or d1 == [-x % 8 for x in d0]:     # unchanged, or the whole passage rotated/mirrored
            continue
        out = list(seq)
        for i, p in zip(run, new):
            out[i] = T.P0 + p
        if T.Grammar().valid(out[out.index(T.SEP_GEN) + 1:]):
            return out, run[a:last + 1 + AFTER]
    return None
