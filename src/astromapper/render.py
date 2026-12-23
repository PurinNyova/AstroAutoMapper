"""Matplotlib renderers: (1) timeline (time x lane) and (2) ring snapshots (top-down screen view)."""
import math

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from .simai import Chart

COL = {"tap": "#e75480", "hold": "#e75480", "slide": "#3a7bd5", "touch": "#2a9d8f", "touch_hold": "#f4a261"}
SENS_R = {"A": 0.92, "B": 0.5, "D": 0.92, "E": 0.62, "C": 0.0}


def xy(pos: str) -> tuple[float, float]:
    """Screen coords, button 1 at upper right (22.5deg CW from top), numbering CW (simai doc)."""
    if pos == "C":
        return 0.0, 0.0
    grp, idx = ("A", int(pos)) if pos.isdigit() else (pos[0], int(pos[1:]))
    ang = (idx - 1) * 45 + (0 if grp in "DE" else 22.5)
    r = 1.0 if pos.isdigit() else SENS_R[grp]
    return r * math.sin(math.radians(ang)), r * math.cos(math.radians(ang))


def lane(pos: str) -> float:
    if pos == "C":
        return 9.5
    if pos.isdigit():
        return int(pos)
    return 10 + "ABDE".index(pos[0]) * 8 + int(pos[1:]) * 0.9


def timeline(ch: Chart, path: str, t0: float = 0, t1: float = 20, title: str = ""):
    fig, ax = plt.subplots(figsize=(14, 5))
    for g in ch.groups:
        if not t0 <= g.time <= t1:
            continue
        for n in g.notes:
            y = lane(n.pos)
            c = "#f1c40f" if n.brk else COL[n.kind]
            ax.scatter(g.time, y, c=c, s=30, marker="*" if n.slides else ("D" if "touch" in n.kind else "o"),
                       edgecolors="k" if n.ex else "none", zorder=3)
            if n.dur:
                ax.plot([g.time, g.time + n.dur], [y, y], c=c, lw=4, alpha=.5)
            for sl in n.slides:
                ts = g.time + sl.delay
                ax.plot([g.time, ts, ts + sl.dur], [y, y, sl.segments[-1].end], c="#3a7bd5", lw=1, ls="--")
    for t, _, b in ch.bpms:
        if t0 <= t <= t1:
            ax.axvline(t, c="gray", lw=.5); ax.text(t, 0.3, f"{b:g}", fontsize=7)
    ax.set_yticks(list(range(1, 9)) + [9.5], [str(i) for i in range(1, 9)] + ["touch"])
    ax.set_xlim(t0, t1); ax.set_xlabel("seconds"); ax.set_title(title)
    fig.tight_layout(); fig.savefig(path, dpi=110); plt.close(fig)


def _seg_points(start: int, s) -> list[tuple[float, float]]:
    """Approximate path polyline for display only."""
    a, b = xy(str(start)), xy(str(s.end))
    if s.shape == "ring":
        a0 = (start - 1) * 45 + 22.5
        d = (s.end - start) % 8 if s.dir == "cw" else -((start - s.end) % 8)
        if d == 0:
            d = 8 if s.dir == "cw" else -8
        return [(math.sin(math.radians(a0 + d * 45 * k / 20)), math.cos(math.radians(a0 + d * 45 * k / 20))) for k in range(21)]
    if s.shape == "fold" or start == s.end:   # curves back to the start: out through the centre and back
        return [a, (0, 0), b]
    if s.shape == "edgefold":
        return [a, xy(f"B{s.mid}"), b]
    if s.shape in ("curve", "edgecurve", "zigzag"):
        c = 0.4 if s.shape == "curve" else 0.55
        sgn = 1 if s.dir in ("cw", "s") else -1
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        return [a, (mx + sgn * c * (a[1] - b[1]) / 2, my - sgn * c * (a[0] - b[0]) / 2), b]
    return [a, b]


def ring(ch: Chart, path: str, t: float, window: float = 1.0, title: str = ""):
    """Notes judged within [t, t+window] drawn on the play area."""
    fig, ax = plt.subplots(figsize=(5, 5))
    ax.add_patch(plt.Circle((0, 0), 1, fill=False, lw=2))
    for i in range(1, 9):
        x, y = xy(str(i)); ax.text(x * 1.12, y * 1.12, str(i), ha="center", va="center")
    for g in ch.groups:
        if not t <= g.time <= t + window:
            continue
        alpha = 1 - 0.7 * (g.time - t) / window
        for n in g.notes:
            x, y = xy(n.pos)
            c = "#f1c40f" if n.brk else COL[n.kind]
            ax.scatter(x, y, s=160, c=c, alpha=alpha, marker="*" if n.slides else ("D" if "touch" in n.kind else "o"))
            for sl in n.slides:
                cur, pts = n.button, []
                for s in sl.segments:
                    pts += _seg_points(cur, s); cur = s.end
                ax.plot(*zip(*pts), c="#3a7bd5", alpha=alpha, lw=2)
                ax.annotate("", xy=pts[-1], xytext=pts[-2], arrowprops=dict(arrowstyle="->", color="#3a7bd5"))
    ax.set_xlim(-1.3, 1.3); ax.set_ylim(-1.3, 1.3); ax.set_aspect("equal"); ax.axis("off"); ax.set_title(title, fontsize=9)
    fig.savefig(path, dpi=100); plt.close(fig)
