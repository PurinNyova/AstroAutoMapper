"""Offline movement diagnostic for rapid tap streams. Never used by generation or training.

Each stream (tap groups of 1-2 buttons, gaps <= 0.4 s, no hold/slide active) gets the cheapest left/right
assignment by dynamic programming; either hand may repeat. Effort is a heuristic, not a measure of comfort."""
from __future__ import annotations

import bisect
import math
from collections import Counter

from .simai import Chart

MAX_GAP, MIN_LEN = 0.4, 5
XY = [(math.sin(a), math.cos(a)) for a in (math.radians(22.5 + 45 * i) for i in range(8))]   # button 1 = index 0
DIST = [[math.dist(a, b) for b in XY] for a in XY]       # ring radius = 1
CROSS = [[max(0.0, XY[l][0] - XY[r][0]) for r in range(8)] for l in range(8)]


def streams(ch: Chart) -> tuple[list[list[tuple[float, tuple[int, ...]]]], int, int]:
    """(streams of (time, buttons), rapid tap notes covered, all rapid button notes)."""
    out, cur, busy_until, covered, rapid = [], [], -1.0, 0, 0
    gs = ch.groups
    for i, g in enumerate(gs):
        btn = [n for n in g.notes if n.button]
        near = (i and g.time - gs[i - 1].time <= MAX_GAP) or (i + 1 < len(gs) and gs[i + 1].time - g.time <= MAX_GAP)
        rapid += len(btn) * bool(near)
        ok = g.time > busy_until + 1e-3 and len(g.notes) <= 2 and all(n.kind == "tap" for n in g.notes)
        if cur and (not ok or g.time - cur[-1][0] > MAX_GAP):
            out.append(cur); cur = []
        if ok:
            cur.append((g.time, tuple(sorted(n.button - 1 for n in g.notes))))
        for n in g.notes:
            busy_until = max([busy_until, g.time + (n.dur or 0)] + [g.time + s.delay + s.dur for s in n.slides])
    out.append(cur)
    out = [s for s in out if len(s) >= MIN_LEN]
    return out, sum(len(b) for s in out for _, b in s), rapid


def _move(a, b, dt):
    """Effort for one hand going from button a to b in dt seconds: travel speed plus the cost of a quick re-hit."""
    dt = max(dt, 0.03)
    return (DIST[a][b] / dt / 8) ** 2 + (0.11 / dt) ** 2


def assign(s) -> list[tuple[float, float, int, float]]:
    """Cheapest assignment as (time, effort, hand, speed, previous button, button, dt) per hand movement."""
    # state: last (time, button) of each hand (None = not used yet) -> (total cost, moves as a linked list)
    states = {(None, None): (0.0, None)}
    for t, bs in s:
        new = {}
        options = [((0, bs[0]),), ((1, bs[0]),)] if len(bs) == 1 else \
            [((0, bs[0]), (1, bs[1])), ((0, bs[1]), (1, bs[0]))]
        for hands, (cost, path) in states.items():
            for opt in options:
                h2, c, p = list(hands), cost, path
                for h, b in opt:
                    if hands[h]:
                        t0, b0 = hands[h]
                        e = _move(b0, b, t - t0)
                        c += e
                        p = ((t, e, h, DIST[b0][b] / max(t - t0, 0.03), b0, b, t - t0), p)
                    h2[h] = (t, b)
                if h2[0] and h2[1]:
                    c += 0.5 * CROSS[h2[0][1]][h2[1][1]]
                k = tuple(h2)
                if k not in new or c < new[k][0]:
                    new[k] = (c, p)
        if len(new) > 64:    # shortcut: beam of 64 states instead of the exact O(n^2) search, raise if streams change
            new = dict(sorted(new.items(), key=lambda x: x[1][0])[:64])
        states = new
    p, out = min(states.values(), key=lambda x: x[0])[1], []
    while p:
        out.append(p[0]); p = p[1]
    return out[::-1]


RATE_EDGES = (4, 6, 8, 10, 13)


def level_bucket(level) -> str:
    s = str(level).strip()
    n = int(s.rstrip("+?") or 0) if s.rstrip("+?").isdigit() else 0
    return "<10" if n < 10 else "10-11" if n < 12 else "14+" if n >= 14 else s.rstrip("?")


def transitions(ch: Chart):
    """[(rate bucket, effort, speed, reversal)] for every hand movement, plus (covered, rapid) note counts."""
    ss, covered, rapid = streams(ch)
    times = sorted(g.time for g in ch.groups for n in g.notes)
    out = []
    for s in ss:
        last = {}
        for t, e, h, v, a, b, dt in assign(s):
            rate = bisect.bisect_right(times, t + 0.5) - bisect.bisect_left(times, t - 0.5)
            step = (XY[b][0] - XY[a][0], XY[b][1] - XY[a][1])
            rev = False
            if h in last and dt < 0.3 and last[h][1] < 0.3:
                q = last[h][0]
                na, nb = math.hypot(*q), math.hypot(*step)
                rev = na > 0.7 and nb > 0.7 and (q[0] * step[0] + q[1] * step[1]) < -0.5 * na * nb
            last[h] = (step, dt)
            out.append((bisect.bisect_right(RATE_EDGES, rate), e, v, rev))
    return out, covered, rapid


def ring_trigrams(ch: Chart) -> Counter:
    """Pairs of successive ring steps in single-tap runs. Independent of hands and of the training edits."""
    out, run, prev = Counter(), [], None
    for g in ch.groups:
        single = len(g.notes) == 1 and g.notes[0].kind == "tap"
        if not single or (prev is not None and g.time - prev > MAX_GAP):
            run = []
        if single:
            run = (run + [g.notes[0].button])[-3:]
            if len(run) == 3:
                d = [(run[1] - run[0]) % 8, (run[2] - run[1]) % 8]
                m = [-x % 8 for x in d]
                out[tuple(min(d, m))] += 1       # mirror images count as one pattern
        prev = g.time
    return out
