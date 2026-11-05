"""M3 playability checker (post-filter + metric). Heuristic rules on an absolute-geometry Chart:

hands      : > 2 simultaneous actions (new taps/holds/stars/touches + holds/slides still in progress)
jack       : same button/sensor hit again < 60 ms after the previous hit/release
jump       : two consecutive single notes < 50 ms apart on opposite sides (button distance 4)
slide_tap  : a tap/hold start on a button that an in-progress slide of this chart traces through
density    : notes in any 2 s window above the level cap (corpus p99 for that level band)
"""
from __future__ import annotations

from collections import Counter

from .simai import Chart

# notes per 2 s, corpus p99 per numeric level floor (reports/m3.json); 15 extrapolated (no corpus charts)
DENSITY_CAP = {1: 6, 2: 8, 3: 10, 4: 12, 5: 14, 6: 16, 7: 16, 8: 21, 9: 22, 10: 23, 11: 25, 12: 34, 13: 49, 14: 61, 15: 70}


def level_num(level: str | None) -> int | None:
    try:
        return int(str(level).rstrip("+?"))
    except ValueError:
        return None


def _slide_buttons(start: int, seg) -> set[int]:
    """Buttons the trace passes near (ring/curve: arc between start and end; others: just the end)."""
    if seg.shape == "ring":
        step = 1 if seg.dir == "cw" else -1
        out, b = set(), start
        for _ in range(8):
            b = (b - 1 + step) % 8 + 1
            out.add(b)
            if b == seg.end:
                break
        return out
    return {seg.end}


def check(ch: Chart, level: str | None = None) -> Counter:
    v = Counter()
    busy: list[tuple[float, float]] = []      # (start, end) of holds/slides
    slide_spans: list[tuple[float, float, set[int]]] = []
    last_hit: dict[str, float] = {}
    times: list[float] = []
    prev_single = None
    for g in ch.groups:
        t = g.time
        active = sum(1 for s, e in busy if s < t - 1e-3 and e > t + 1e-3)
        if active + len(g.notes) > 2:
            v["hands"] += 1
        for n in g.notes:
            times.append(t)
            if n.pos in last_hit and t - last_hit[n.pos] < 0.06:
                v["jack"] += 1
            end = t + (n.dur or 0)
            last_hit[n.pos] = end
            if n.dur:
                busy.append((t, end))
            if n.button and any(s < t - 1e-3 and e > t + 1e-3 and n.button in bs for s, e, bs in slide_spans):
                v["slide_tap"] += 1
            for sl in n.slides:
                s0, cur, bs = t + sl.delay, n.button, set()
                for seg in sl.segments:
                    bs |= _slide_buttons(cur, seg); cur = seg.end
                busy.append((s0, s0 + sl.dur))
                slide_spans.append((s0, s0 + sl.dur, bs))
        if len(g.notes) == 1 and g.notes[0].button:
            b = g.notes[0].button
            if prev_single and t - prev_single[0] < 0.05 and abs((b - prev_single[1]) % 8) == 4:
                v["jump"] += 1
            prev_single = (t, b)
        else:
            prev_single = None
    lv = level_num(level)
    if lv is not None and times:
        cap, j = DENSITY_CAP.get(max(1, min(15, lv)), 36), 0
        for i, t in enumerate(times):
            while times[j] < t - 2.0:
                j += 1
            if i - j + 1 > cap:
                v["density"] += 1
                break
    return v


def violation_rate(ch: Chart, level: str | None = None) -> float:
    """Violations per note (excluding density, which is per chart)."""
    n = sum(len(g.notes) for g in ch.groups)
    c = check(ch, level)
    return (sum(c.values()) - c["density"]) / max(n, 1)
