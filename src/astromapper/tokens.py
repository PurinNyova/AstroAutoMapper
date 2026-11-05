"""M2 vocabulary, chart<->token conversion and the grammar logit mask (docs/design.md §4-5).

Time is in ticks of 1/24 beat (1/96 measure). A window covers W = 16 beats = 384 ticks.
Geometry is absolute (positions, slide ends/waypoints and CW/CCW are real), so rotation/mirror
augmentation is a pure token permutation (`remap`).
"""
from __future__ import annotations

import json
import pathlib

import numpy as np

from .simai import Chart, Group, Note, Segment, Slide, rot_pos

TPB = 24                 # ticks per beat
W_BEATS = 16
W = W_BEATS * TPB        # ticks per window
MAX_DUR_B = 32
MAX_GROUP = 4            # notes per instant at generation; corpus: 99.8% of groups have <= 2

LEVELS = [str(i) for i in range(0, 16)] + [f"{i}+" for i in range(1, 16)]
CHARTERS = json.loads((pathlib.Path(__file__).parent / "charters.json").read_text(encoding="utf-8"))
SENSORS = [f"{g}{i}" for g in "AB" for i in range(1, 9)] + ["C"] + [f"{g}{i}" for g in "DE" for i in range(1, 9)]
BUTTONS = [str(i) for i in range(1, 9)]
POSITIONS = BUTTONS + SENSORS
TYPES = ["TAP", "HOLD", "STAR", "TOUCH", "TOUCH_HOLD"]
FLAGS = ["BREAK", "EX", "FIREWORK"]
SHAPES = ["straight", "ring_cw", "ring_ccw", "fold", "curve_cw", "curve_ccw", "edgecurve_cw", "edgecurve_ccw",
          "zigzag_s", "zigzag_z", "fan", "edgefold"]

VOCAB = (["PAD", "BOS", "EOS", "SEP_CTX", "SEP_GEN", "EACH"]
         + [f"SLOT_{i}" for i in range(1, 8)] + [f"LV_{l}" for l in LEVELS] + ["LV_UNK"]
         + [f"CH_{i}" for i in range(len(CHARTERS))] + ["CH_UNK", "TOUCH_ON", "TOUCH_OFF"]
         + [f"T_{i}" for i in range(W)] + TYPES + [f"P_{p}" for p in POSITIONS] + FLAGS
         + ["SLIDE", "SLIDE_BREAK"] + [f"S_{s}" for s in SHAPES]
         + [f"DB_{i}" for i in range(MAX_DUR_B + 1)] + [f"DF_{i}" for i in range(TPB)])
ID = {t: i for i, t in enumerate(VOCAB)}
V = len(VOCAB)
PAD, BOS, EOS, SEP_CTX, SEP_GEN, EACH = (ID[t] for t in ("PAD", "BOS", "EOS", "SEP_CTX", "SEP_GEN", "EACH"))
T0, P0, DB0, DF0 = ID["T_0"], ID["P_1"], ID["DB_0"], ID["DF_0"]
TYPE_IDS = [ID[t] for t in TYPES]
FLAG_IDS = [ID[f] for f in FLAGS]
SHAPE_IDS = [ID[f"S_{s}"] for s in SHAPES]
BTN_IDS = [ID[f"P_{p}"] for p in BUTTONS]
SENSOR_IDS = [ID[f"P_{p}"] for p in SENSORS]

# legal relative (end - start) % 8 per shape; edgefold: legal (end_rel, mid_rel). Derived from corpus
# (reports/design_stats.json, combos with >= 10 uses); symmetric under mirror (r -> -r).
REL_END = {"straight": {2, 3, 4, 5, 6}, "fold": {1, 2, 3, 5, 6, 7}, "fan": {4}, "zigzag_s": {4}, "zigzag_z": {4},
           **{s: set(range(8)) for s in ("ring_cw", "ring_ccw", "curve_cw", "curve_ccw", "edgecurve_cw", "edgecurve_ccw")},
           "edgefold": {1, 2, 3, 4, 5, 6, 7}}
EDGEFOLD = {(1, 6), (2, 6), (3, 6), (4, 2), (4, 6), (5, 2), (6, 2), (7, 2)}


def slot_tok(slot: int) -> int:
    return ID[f"SLOT_{slot}"]


def level_tok(level: str | None) -> int:
    return ID.get(f"LV_{(level or '').strip()}", ID["LV_UNK"])


def charter_tok(des: str | None) -> int:
    d = (des or "").strip()
    return ID[f"CH_{CHARTERS.index(d)}"] if d in CHARTERS else ID["CH_UNK"]


def prefix(slot: int, level: str | None, des: str | None, touch: bool) -> list[int]:
    return [BOS, slot_tok(slot), level_tok(level), charter_tok(des), ID["TOUCH_ON" if touch else "TOUCH_OFF"]]


# ---------------------------------------------------------------- tempo map helpers
def _seg(bpms, key, x):
    j = 0
    for i, s in enumerate(bpms):
        if s[key] <= x + 1e-9:
            j = i
    return bpms[j]


def beat_to_sec(bpms, b: float) -> float:
    t, bb, bpm = _seg(bpms, 1, b)
    return t + (b - bb) * 60.0 / bpm


def sec_to_beat(bpms, s: float) -> float:
    t, bb, bpm = _seg(bpms, 0, s)
    return bb + (s - t) * bpm / 60.0


def bpm_at_beat(bpms, b: float) -> float:
    return _seg(bpms, 1, b)[2]


# ---------------------------------------------------------------- chart -> events
def _dur(ticks: int, allow_zero: bool) -> list[int]:
    ticks = max(0 if allow_zero else 1, min(ticks, MAX_DUR_B * TPB + TPB - 1))
    return [DB0 + ticks // TPB, DF0 + ticks % TPB]


def _shape_name(s: Segment) -> str:
    return s.shape + (f"_{s.dir}" if s.shape in ("ring", "curve", "edgecurve", "zigzag") else "")


def note_tokens(n: Note, bpm: float) -> list[int]:
    kind = {"tap": "TAP", "hold": "HOLD", "slide": "STAR", "touch": "TOUCH", "touch_hold": "TOUCH_HOLD"}[n.kind]
    out = [ID[kind], ID[f"P_{n.pos}"]]
    out += [ID[f] for f, on in zip(FLAGS, (n.brk, n.ex, n.firework)) if on]
    tick = lambda sec: int(round(sec * bpm / 60.0 * TPB))
    if kind in ("HOLD", "TOUCH_HOLD"):
        out += _dur(0 if n.dur is None else tick(n.dur), allow_zero=n.dur is None and kind == "HOLD")
    for sl in n.slides:
        out += [ID["SLIDE"]] + ([ID["SLIDE_BREAK"]] if sl.brk else [])
        for s in sl.segments:
            out += [ID[f"S_{_shape_name(s)}"], ID[f"P_{s.end}"]] + ([ID[f"P_{s.mid}"]] if s.shape == "edgefold" else [])
        out += _dur(tick(sl.dur), allow_zero=False)
    return out


def _note_key(toks: list[int]):
    return toks[0], toks[1]


def chart_events(ch: Chart) -> dict[int, list[list[int]]]:
    """{tick: [note token lists]} with notes snapped to 1/24 beat. Groups snapping to one tick merge."""
    ev: dict[int, list[list[int]]] = {}
    for g in ch.groups:
        k = int(round(g.beat * TPB))
        lst = ev.setdefault(k, [])
        for n in g.notes:
            if n.mine:
                continue
            lst.append(note_tokens(n, g.bpm))
    for k in ev:
        seen, uniq = set(), []
        for t in sorted(ev[k], key=_note_key):
            if t[1] not in seen:         # one note per position per instant
                seen.add(t[1]); uniq.append(t)
        ev[k] = uniq
    return {k: v for k, v in ev.items() if v}


def window_tokens(ev: dict, w0: int, remap: np.ndarray | None = None) -> list[int]:
    """Tokens for ticks [w0, w0+W) (times relative to w0), notes canonically ordered after remap."""
    out = []
    for k in sorted(k for k in ev if w0 <= k < w0 + W):
        notes = [list(remap[t]) if remap is not None else t for t in ev[k]]
        out.append(T0 + k - w0)
        for i, t in enumerate(sorted(notes, key=_note_key)):
            if i:
                out.append(EACH)
            out += t
    return out


def remap_table(k: int, mirror: bool) -> np.ndarray:
    """Token permutation equal to simai.transform(chart, k, mirror)."""
    r = np.arange(V)
    for p in POSITIONS:
        r[ID[f"P_{p}"]] = ID[f"P_{rot_pos(p, k, mirror)}"]
    if mirror:
        for a, b in (("cw", "ccw"), ("s", "z")):
            for s in SHAPES:
                if s.endswith("_" + a):
                    t = s[:-len(a)] + b
                    r[ID[f"S_{s}"]], r[ID[f"S_{t}"]] = ID[f"S_{t}"], ID[f"S_{s}"]
    return r


# ---------------------------------------------------------------- tokens -> chart
def _ticks(db: int, df: int) -> int:
    return (db - DB0) * TPB + (df - DF0)


def decode_events(toks: list[int], w0: int) -> list[tuple[int, list[list[int]]]]:
    """Split generated tokens (after SEP_GEN) into [(abs_tick, [note tokens])]."""
    out = []
    for t in toks:
        if t == EOS:
            break
        if T0 <= t < T0 + W:
            out.append((w0 + t - T0, [[]]))
        elif not out:
            continue
        elif t == EACH:
            out[-1][1].append([])
        else:
            out[-1][1][-1].append(t)
    return out


def events_to_chart(events: list[tuple[int, list[list[int]]]], bpms) -> Chart:
    groups = []
    for k, notes in sorted(events, key=lambda e: e[0]):
        b = k / TPB
        bpm = bpm_at_beat(bpms, b)
        sec = lambda ticks: ticks / TPB * 60.0 / bpm
        ns = []
        for t in notes:
            if len(t) < 2:
                continue
            kind = {"TAP": "tap", "HOLD": "hold", "STAR": "slide", "TOUCH": "touch", "TOUCH_HOLD": "touch_hold"}[VOCAB[t[0]]]
            n = Note(VOCAB[t[1]][2:], kind)
            i = 2
            while i < len(t) and t[i] in FLAG_IDS:
                setattr(n, {"BREAK": "brk", "EX": "ex", "FIREWORK": "firework"}[VOCAB[t[i]]], True); i += 1
            if kind in ("hold", "touch_hold"):
                d = _ticks(t[i], t[i + 1]); i += 2
                n.dur = sec(d) if d else (None if kind == "hold" else sec(1))
            while i < len(t) and t[i] == ID["SLIDE"]:
                i += 1
                sl = Slide([], 60.0 / bpm, 0.0)
                if t[i] == ID["SLIDE_BREAK"]:
                    sl.brk = True; i += 1
                while t[i] in SHAPE_IDS:
                    name = VOCAB[t[i]][2:]
                    shape, _, d = name.partition("_")
                    end = int(VOCAB[t[i + 1]][2:]); i += 2
                    mid = 0
                    if shape == "edgefold":
                        mid = int(VOCAB[t[i]][2:]); i += 1
                    sl.segments.append(Segment(shape, end, d, mid))
                sl.dur = sec(_ticks(t[i], t[i + 1])); i += 2
                n.slides.append(sl)
            ns.append(n)
        if ns:
            groups.append(Group(beat_to_sec(bpms, b), b, bpm, ns))
    return Chart(groups, list(bpms))


# ---------------------------------------------------------------- grammar mask
class Grammar:
    """State machine over generated tokens. `mask()` = allowed next ids; `step(tok)` advances.
    occ: {position: end_tick} of holds active from earlier windows (ticks relative to this window)."""

    def __init__(self, touch: bool = True, occ: dict[str, int] | None = None, min_time: int = 0):
        self.touch = touch
        self.occ = dict(occ or {})
        self.min_time = min_time
        self.phase = "grp"
        self.t = -1
        self.used: set[int] = set()
        self.done = False

    def _end_ok(self) -> list[int]:
        return ([EACH] if len(self.used) < MAX_GROUP else []) + self._times() + [EOS]

    def _times(self) -> list[int]:
        lo = max(self.t + 1, self.min_time)
        return list(range(T0 + lo, T0 + W))

    def _positions(self) -> list[int]:
        pool = BTN_IDS if self.kind in ("TAP", "HOLD", "STAR") else SENSOR_IDS
        return [p for p in pool if p not in self.used and self.occ.get(VOCAB[p][2:], -1) <= self.t]

    def allowed(self) -> list[int]:
        ph = self.phase
        if ph == "grp":
            return self._times() + [EOS]
        if ph == "type":
            types = TYPE_IDS if self.touch else TYPE_IDS[:3]
            return [t for t in types if (BTN_IDS if t in TYPE_IDS[:3] else SENSOR_IDS) and
                    any(p not in self.used for p in (BTN_IDS if t in TYPE_IDS[:3] else SENSOR_IDS))]
        if ph == "pos":
            return self._positions()
        if ph == "flags":
            nxt = [f for f in FLAG_IDS if f > self.flag]
            if self.kind in ("HOLD", "TOUCH_HOLD"):
                return nxt + list(range(DB0, DB0 + MAX_DUR_B + 1))
            if self.kind == "STAR":
                return nxt + [ID["SLIDE"]]
            return nxt + self._end_ok()
        if ph == "durB":
            return list(range(DB0, DB0 + MAX_DUR_B + 1))
        if ph == "durF":
            zero_ok = self.db > 0 or (self.kind == "HOLD" and not self.in_slide)
            return list(range(DF0 + (0 if zero_ok else 1), DF0 + TPB))
        if ph == "sbrk":
            return [ID["SLIDE_BREAK"]] + SHAPE_IDS
        if ph == "shape":
            return SHAPE_IDS
        if ph == "end":
            rel = REL_END[self.shape]
            return [BTN_IDS[(self.v - 1 + r) % 8] for r in rel]
        if ph == "mid":
            er = (self.end - self.v) % 8
            return [BTN_IDS[(self.v - 1 + m) % 8] for e, m in EDGEFOLD if e == er]
        if ph == "after_seg":
            return SHAPE_IDS + list(range(DB0, DB0 + MAX_DUR_B + 1))
        if ph == "after_slide":
            return [ID["SLIDE"]] + self._end_ok()
        if ph == "note_end":
            return self._end_ok()
        raise AssertionError(ph)

    def mask(self) -> np.ndarray:
        m = np.zeros(V, bool)
        m[self.allowed()] = True
        return m

    def step(self, tok: int):
        ph = self.phase
        if tok == EOS:
            self.done = True; self.phase = "done"; return
        if T0 <= tok < T0 + W and ph in ("grp", "flags", "note_end", "after_slide"):
            self.t = tok - T0; self.used = set(); self.phase = "type"; return
        if tok == EACH:
            self.phase = "type"; return
        if ph == "type":
            self.kind = VOCAB[tok]; self.flag = -1; self.in_slide = False; self.phase = "pos"
        elif ph == "pos":
            self.pos = tok; self.used.add(tok); self.phase = "flags"
        elif ph == "flags" and tok in FLAG_IDS:
            self.flag = tok
        elif ph in ("flags", "after_slide") and tok == ID["SLIDE"]:
            self.in_slide = True; self.v = int(VOCAB[self.pos][2:]); self.phase = "sbrk"
        elif ph in ("flags", "durB", "after_seg") and DB0 <= tok <= DB0 + MAX_DUR_B:
            self.db = tok - DB0; self.phase = "durF"
        elif ph == "durF":
            d = self.db * TPB + tok - DF0
            if self.in_slide:
                self.phase = "after_slide"
            else:
                self.occ[VOCAB[self.pos][2:]] = self.t + max(d, 1)
                self.phase = "note_end"
        elif ph in ("sbrk", "shape", "after_seg") and tok in SHAPE_IDS:
            self.shape = VOCAB[tok][2:]; self.phase = "end"
        elif ph == "sbrk" and tok == ID["SLIDE_BREAK"]:
            self.phase = "shape"
        elif ph == "end":
            self.end = int(VOCAB[tok][2:])
            if self.shape == "edgefold":
                self.phase = "mid"
            else:
                self.v = self.end; self.phase = "after_seg"
        elif ph == "mid":
            self.v = self.end; self.phase = "after_seg"
        else:
            raise ValueError(f"illegal {VOCAB[tok]} in phase {ph}")

    def valid(self, toks: list[int]) -> bool:
        try:
            for t in toks:
                if t not in self.allowed():
                    return False
                self.step(t)
                if self.done:
                    return True
            return True
        except Exception:
            return False
