"""simai (maidata.txt) parser/serializer with an absolute-geometry canonical form.

Ground truth: SimaiSharp (Tokenizer/NoteReader/SlideReader/Deserializer) and
https://w.atwiki.jp/simai/pages/1003.html. Rules used (all verified there):
  step seconds = 240 / bpm / N  ({N});  {#s} -> step = s seconds
  (bpm) keeps the current {N}; time only advances at ','
  hold [a:b] = 240/bpm/a*b s;  [bpm#a:b] uses bpm;  [#s] explicit seconds;  bare 'h' = pseudo hold
  slide default wait = 1 beat (60/bpm); [bpm#a:b] wait+dur at bpm; [bpm#s]; [d##s]; [d##a:b]; [d##bpm#a:b]
  '>' on buttons 1,2,7,8 is CW, on 3..6 is CCW ('<' the opposite); '^' = shortest arc;
  q/qq = CW, p/pp = CCW; s/z zigzag; V has a waypoint; w fan; '*' multi-slide; chain = consecutive shapes
  '/' each, '`' pseudo-each (+1 ms per element), tap pairs '12'; '||' comment; 'E' end.
Internally rings/curves store an absolute direction ('cw'/'ccw'); simai chars are derived only on I/O.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from fractions import Fraction

SLIDE_CHARS = set("-><^pqvVszw")
DECOS = set("bxfm$@?!h")
WS = re.compile(r"[\s\u3000\u2002\u2008\u2028\u2029]+")


class SimaiError(ValueError):
    pass


# ---------------------------------------------------------------- data model
@dataclass
class Segment:
    shape: str            # straight ring fold curve zigzag edgefold edgecurve fan
    end: int              # button 1..8 (absolute)
    dir: str = ""         # ring/curve/edgecurve: cw|ccw ; zigzag: s|z
    mid: int = 0          # edgefold waypoint
    dur: float | None = None  # per-segment seconds (only when charted per segment)


@dataclass
class Slide:
    segments: list[Segment]
    delay: float          # seconds before the star moves
    dur: float            # total trace seconds
    brk: bool = False


@dataclass
class Note:
    pos: str              # "1".."8" or sensor "A1".."E8", "C"
    kind: str = "tap"     # tap hold slide touch touch_hold
    brk: bool = False
    ex: bool = False
    firework: bool = False
    mine: bool = False
    star: str = ""        # "" | "$" | "$$" | "@"
    nostar: str = ""      # "" | "?" | "!"
    dur: float | None = None   # hold seconds; None for pseudo hold 'h'
    slides: list[Slide] = field(default_factory=list)

    @property
    def button(self) -> int:
        return int(self.pos) if self.pos.isdigit() else 0


@dataclass
class Group:
    time: float           # seconds from chart start (before &first)
    beat: float           # quarter-note beats from chart start
    bpm: float            # bpm active at this time
    notes: list[Note]
    broken: bool = False  # pseudo-each with '`'


@dataclass
class Chart:
    groups: list[Group]
    bpms: list[tuple[float, float, float]]  # (time, beat, bpm)
    end: float | None = None                # 'E' time
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- geometry
def ring_dir_from_char(c: str, start: int, end: int) -> str:
    if c == "^":
        d = end - start   # SimaiSharp DetermineRingType default branch, incl. its 180deg tie-break
        return "cw" if (0 <= d <= 4 or d < -4) else "ccw"
    top = start in (1, 2, 7, 8)
    right = c == ">"
    return "cw" if right == top else "ccw"


def ring_char(start: int, d: str) -> str:
    top = start in (1, 2, 7, 8)
    return ">" if (d == "cw") == top else "<"


def rot_pos(pos: str, k: int, mirror: bool) -> str:
    """Rotate k*45deg CW, optionally after left-right mirror (MajdataEdit Mirror.cs maps)."""
    if pos == "C" or pos.startswith("C"):
        return "C"
    grp, idx = ("", int(pos)) if pos.isdigit() else (pos[0], int(pos[1:]))
    if mirror:
        idx = ((2 - idx) % 8 or 8) if grp in ("D", "E") else 9 - idx
    idx = (idx - 1 + k) % 8 + 1
    return f"{grp}{idx}"


def transform(chart: Chart, k: int = 0, mirror: bool = False) -> Chart:
    """Augment: mirror (swaps CW/CCW, s/z) then rotate by k*45deg. Works on absolute geometry."""
    flip = {"cw": "ccw", "ccw": "cw", "s": "z", "z": "s"}
    rb = lambda b: int(rot_pos(str(b), k, mirror)) if b else 0
    groups = []
    for g in chart.groups:
        notes = []
        for n in g.notes:
            slides = [Slide([Segment(s.shape, rb(s.end), flip.get(s.dir, s.dir) if mirror else s.dir,
                                     rb(s.mid), s.dur) for s in sl.segments], sl.delay, sl.dur, sl.brk)
                      for sl in n.slides]
            notes.append(Note(rot_pos(n.pos, k, mirror), n.kind, n.brk, n.ex, n.firework, n.mine,
                              n.star, n.nostar, n.dur, slides))
        groups.append(Group(g.time, g.beat, g.bpm, notes, g.broken))
    return Chart(groups, list(chart.bpms), chart.end)


# ---------------------------------------------------------------- parser
class _P:
    def __init__(self, text: str):
        text = re.sub(r"\|\|[^\n]*", "", text)
        self.s = WS.sub("", text)
        self.i = 0
        self.bpm = 0.0
        self.div = 4.0
        self.step_sec: float | None = None   # set by {#s}
        self.time = 0.0
        self.beat = 0.0
        self.warn: list[str] = []

    def peek(self, o=0):
        j = self.i + o
        return self.s[j] if j < len(self.s) else ""

    def section(self, close):
        j = self.s.find(close, self.i)
        if j < 0:
            raise SimaiError(f"unterminated section at {self.i}")
        v = self.s[self.i + 1:j]
        self.i = j + 1
        return v

    def loc(self) -> str | None:
        c, d = self.peek(), self.peek(1)
        if c in "12345678":
            self.i += 1
            return c
        if c == "C":
            self.i += 2 if d in "12" else 1
            return "C"
        if c in "ABDE" and d in "12345678":
            self.i += 2
            return c + d
        return None

    # durations -------------------------------------------------------
    def beats_len(self, spec: str, bpm: float) -> float:
        if ":" in spec:
            a, b = spec.split(":")
            a, b = float(a), float(b)
            if a <= 0:
                raise SimaiError(f"bad duration {spec}")
            return 240.0 / bpm / a * b
        return float(spec)

    def hold_len(self, spec: str) -> float:
        if spec.startswith("#"):
            return float(spec[1:])
        if "#" in spec:
            bpm, rest = spec.split("#", 1)
            return self.beats_len(rest, float(bpm))
        return self.beats_len(spec, self.bpm)

    def slide_len(self, spec: str) -> tuple[float, float]:
        delay = 60.0 / self.bpm
        if "##" in spec:
            d, rest = spec.split("##", 1)
            delay = float(d)
            if "#" in rest:
                bpm, rest = rest.split("#", 1)
                return delay, self.beats_len(rest, float(bpm))
            return delay, self.beats_len(rest, self.bpm)
        if "#" in spec:
            bpm, rest = spec.split("#", 1)
            if bpm == "":
                return delay, float(rest)
            bpm = float(bpm)
            return 60.0 / bpm, self.beats_len(rest, bpm)
        return delay, self.beats_len(spec, self.bpm)

    # notes -----------------------------------------------------------
    def note(self, pos: str) -> Note:
        n = Note(pos, "tap" if pos.isdigit() else "touch")
        while True:
            c = self.peek()
            if c in DECOS and c:
                self.i += 1
                if c == "b": n.brk = True
                elif c == "x": n.ex = True
                elif c == "f": n.firework = True
                elif c == "m": n.mine = True
                elif c == "$": n.star = "$$" if n.star == "$" else "$"
                elif c == "@": n.star = "@"
                elif c in "?!": n.nostar = c
                elif c == "h":
                    n.kind = "hold" if pos.isdigit() else "touch_hold"
            elif c == "[" and not n.slides:
                if n.kind == "tap":
                    n.kind = "hold"   # SimaiSharp ReadDuration forces hold
                elif n.kind == "touch":
                    n.kind = "touch_hold"
                n.dur = self.hold_len(self.section("]"))
                if n.dur <= 0:
                    raise SimaiError("non-positive hold")
            elif c in SLIDE_CHARS and c:
                if not pos.isdigit():
                    raise SimaiError("slide from sensor")
                if n.kind == "hold":
                    raise SimaiError("slide from hold")
                n.kind = "slide"
                n.slides.append(self.slide(int(pos)))
                if self.peek() == "*":
                    self.i += 1
                    if self.peek() not in SLIDE_CHARS:
                        raise SimaiError("'*' not followed by slide")
            else:
                return n

    def slide(self, start: int) -> Slide:
        segs: list[Segment] = []
        timed: list[tuple[float, float] | None] = []
        brk = False
        cur = start
        while self.peek() in SLIDE_CHARS and self.peek():
            c = self.peek()
            self.i += 1
            if c in "pq" and self.peek() == c:
                self.i += 1
                c = c * 2
            v1 = self.loc()
            if v1 is None or not v1.isdigit():
                raise SimaiError(f"slide vertex expected at {self.i}")
            b1 = int(v1)
            if c == "V":
                v2 = self.loc()
                if v2 is None or not v2.isdigit():
                    raise SimaiError("V needs two vertices")
                seg = Segment("edgefold", int(v2), mid=b1)
            elif c == "-": seg = Segment("straight", b1)
            elif c in "<>^": seg = Segment("ring", b1, ring_dir_from_char(c, cur, b1))
            elif c == "v": seg = Segment("fold", b1)
            elif c == "q": seg = Segment("curve", b1, "cw")
            elif c == "p": seg = Segment("curve", b1, "ccw")
            elif c == "qq": seg = Segment("edgecurve", b1, "cw")
            elif c == "pp": seg = Segment("edgecurve", b1, "ccw")
            elif c in "sz": seg = Segment("zigzag", b1, c)
            else: seg = Segment("fan", b1)
            segs.append(seg)
            cur = seg.end
            t = None
            while self.peek() in ("[", "b"):
                if self.peek() == "b":
                    self.i += 1
                    brk = True
                else:
                    if t is not None:
                        raise SimaiError("two durations on one segment")
                    t = self.slide_len(self.section("]"))
            timed.append(t)
        if timed[-1] is None:
            raise SimaiError("slide without duration")
        given = [t for t in timed if t is not None]
        delay = given[0][0]
        if len(given) == 1:
            dur = given[0][1]
        else:
            if any(t is None for t in timed):
                raise SimaiError("chain with partial per-segment durations")
            for s, t in zip(segs, timed):
                s.dur = t[1]
            dur = sum(t[1] for t in timed)
        if dur <= 0:
            raise SimaiError("non-positive slide")
        return Slide(segs, delay, dur, brk)

    def run(self) -> Chart:
        groups: list[Group] = []
        bpms: list[tuple[float, float, float]] = []
        cur: Group | None = None
        end = None
        while self.i < len(self.s):
            c = self.peek()
            if c == "(":
                self.bpm = float(self.section(")"))
                self.step_sec = None   # SimaiSharp: (bpm) overrides the tempo set by {#s}
                if self.bpm <= 0:
                    raise SimaiError("bpm<=0")
                if bpms and abs(bpms[-1][0] - self.time) < 1e-9:
                    bpms.pop()
                bpms.append((self.time, self.beat, self.bpm))
            elif c == "{":
                v = self.section("}")
                if v.startswith("#"):
                    self.step_sec = float(v[1:])
                    self.div = 4.0   # SimaiSharp SetSeconds resets subdivisions to 4
                else:
                    self.div = float(v)
                    self.step_sec = None
                    if self.div <= 0:
                        raise SimaiError("div<=0")
            elif c == ",":
                self.i += 1
                if cur is not None:
                    groups.append(cur)
                    cur = None
                if self.bpm <= 0:
                    raise SimaiError("step before bpm")
                if self.step_sec is not None:
                    self.time += self.step_sec
                    self.beat += self.step_sec * self.bpm / 60.0
                else:
                    self.time += 240.0 / self.bpm / self.div
                    self.beat += 4.0 / self.div
            elif c == "E" and not self.peek(1).isdigit():
                self.i += 1
                end = self.time
            elif c == "/":
                self.i += 1
            elif c == "`":
                self.i += 1
                if cur is not None:
                    cur.broken = True
            elif c == "0":
                self.i += 1   # SimaiSharp: forces EACH style; no note
            else:
                pos = self.loc()
                if pos is None:
                    raise SimaiError(f"unexpected {c!r} at {self.i}: ...{self.s[max(0, self.i-15):self.i+15]}")
                if self.bpm <= 0:
                    raise SimaiError("note before bpm")
                if cur is None:
                    cur = Group(self.time, self.beat, self.bpm, [])
                cur.notes.append(self.note(pos))
        if cur is not None:
            groups.append(cur)
        return Chart(groups, bpms, end, self.warn)


def parse_chart(text: str) -> Chart:
    return _P(text).run()


# ---------------------------------------------------------------- serializer
def _frac(x: float, maxden: int = 1536, tol: float = 1e-5) -> Fraction | None:
    f = Fraction(x).limit_denominator(maxden)
    return f if abs(float(f) - x) < tol and f > 0 else None


def _fmt(x: float) -> str:
    return f"{x:.6f}".rstrip("0").rstrip(".")


def _len_str(sec: float, bpm: float) -> str:
    """a:b form at bpm if clean, else seconds."""
    f = _frac(sec * bpm / 240.0)       # length in whole notes
    if f is not None:
        return f"{f.denominator}:{f.numerator}"
    return None


def _hold_str(sec: float, bpm: float) -> str:
    s = _len_str(sec, bpm)
    return f"[{s}]" if s else f"[#{_fmt(sec)}]"


def _slide_dur_str(delay: float, dur: float, bpm: float) -> str:
    s = _len_str(dur, bpm)
    if abs(delay - 60.0 / bpm) < 1e-6:
        return f"[{s}]" if s else f"[{_fmt(delay)}##{_fmt(dur)}]"
    return f"[{_fmt(delay)}##{s if s else _fmt(dur)}]"


def note_str(n: Note, bpm: float) -> str:
    out = n.pos
    if n.brk: out += "b"
    if n.ex: out += "x"
    if n.mine: out += "m"
    out += n.star + n.nostar
    if n.kind in ("hold", "touch_hold"):
        out += "h"
    if n.firework: out += "f"
    if n.kind in ("hold", "touch_hold") and n.dur is not None:
        out += _hold_str(n.dur, bpm)
    paths = []
    for sl in n.slides:
        cur, p = n.button, ""
        for s in sl.segments:
            if s.shape == "straight": p += f"-{s.end}"
            elif s.shape == "ring": p += f"{ring_char(cur, s.dir)}{s.end}"
            elif s.shape == "fold": p += f"v{s.end}"
            elif s.shape == "curve": p += ("q" if s.dir == "cw" else "p") + str(s.end)
            elif s.shape == "edgecurve": p += ("qq" if s.dir == "cw" else "pp") + str(s.end)
            elif s.shape == "zigzag": p += f"{s.dir}{s.end}"
            elif s.shape == "edgefold": p += f"V{s.mid}{s.end}"
            elif s.shape == "fan": p += f"w{s.end}"
            if s.dur is not None:
                p += _slide_dur_str(sl.delay if s is sl.segments[0] else 60.0 / bpm, s.dur, bpm)
            cur = s.end
        if sl.segments[0].dur is None:
            p += _slide_dur_str(sl.delay, sl.dur, bpm)
        if sl.brk:
            p += "b"
        paths.append(p)
    return out + "*".join(paths)


def serialize_chart(ch: Chart) -> str:
    """Canonical simai text. Each gap between anchors (groups/bpm changes/end) becomes {N} + commas."""
    anchors: list[tuple[float, int, object]] = []
    for t, b, bpm in ch.bpms:
        anchors.append((t, 0, bpm))
    for g in ch.groups:
        anchors.append((g.time, 1, g))
    if ch.end is not None:
        anchors.append((ch.end, 2, None))
    anchors.sort(key=lambda a: (round(a[0], 6), a[1]))
    if ch.end is not None:
        # SimaiSharp's lexer reads E+next char as a sensor, so E must be the last character. Tempo changes
        # at/after E affect nothing; drop them.
        anchors = [a for a in anchors if a[1] == 2 or a[0] < ch.end - 1e-6] if anchors[-1][1] != 2 else anchors
    # Layout per anchor: [(bpm)] [{N}] note-text ,,,  -- SimaiSharp rejects (bpm)/{N} directly after a note,
    # so the divisor for the gap that follows an anchor is written before the anchor's own text.
    out: list[str] = []
    t_now, bpm, div = 0.0, None, None
    for i, (t, kind, obj) in enumerate(anchors):
        if kind == 0:
            bpm = obj
            out.append(f"({_fmt(bpm)})")
            if div is None:
                out.append("{4}")
                div = 4
            if i + 1 < len(anchors) and abs(anchors[i + 1][0] - t) < 1e-6:
                continue   # a note/end at the same instant carries the steps
        steps = ""
        if i + 1 < len(anchors):
            gap = anchors[i + 1][0] - t_now
            if gap > 1e-6:
                f = _frac(gap * bpm / 240.0, 1536) or _frac(gap * bpm / 240.0, 100000, 1e-7)
                if f is not None:
                    if f.denominator != div:
                        out.append(f"{{{f.denominator}}}")
                        div = f.denominator
                    steps = "," * f.numerator
                    t_now += float(f) * 240.0 / bpm   # track emitted time so rounding never accumulates
                else:
                    out.append(f"{{#{_fmt(gap)}}}")
                    div = None
                    steps = ","
                    t_now += float(_fmt(gap))
        if kind == 1:
            out.append(("`" if obj.broken else "/").join(note_str(n, bpm) for n in obj.notes))
        elif kind == 2:
            out.append("E")
        out.append(steps)
    text = "".join(out)
    if ch.end is None:
        text += ","
    return text


# ---------------------------------------------------------------- maidata file
def read_maidata(path) -> list[tuple[str, str]]:
    """Ordered (key, value) pairs; mirrors SimaiFile.ToKeyValuePairs."""
    raw = open(path, "rb").read().decode("utf-8-sig", errors="replace")
    pairs, key, buf = [], None, []
    for line in raw.splitlines():
        if line.startswith("&"):
            if key is not None:
                pairs.append((key, "\n".join(buf).rstrip()))
            k, _, v = line[1:].partition("=")
            key, buf = k, [v]
        elif key is not None:
            buf.append(line)
    if key is not None:
        pairs.append((key, "\n".join(buf).rstrip()))
    return pairs


def write_maidata(pairs: list[tuple[str, str]]) -> str:
    return "\n".join(f"&{k}={v}" for k, v in pairs) + "\n"


def charts_equal(a: Chart, b: Chart, tol: float = 2e-4) -> str | None:
    """Return None if equal, else a description of the first difference."""
    if len(a.groups) != len(b.groups):
        return f"group count {len(a.groups)} != {len(b.groups)}"
    close = lambda x, y: (x is None and y is None) or (x is not None and y is not None and abs(x - y) < tol)
    for ga, gb in zip(a.groups, b.groups):
        if not close(ga.time, gb.time):
            return f"time {ga.time} != {gb.time}"
        if ga.broken != gb.broken:
            return f"broken @ {ga.time}"
        if len(ga.notes) != len(gb.notes):
            return f"notes @ {ga.time}"
        for na, nb in zip(ga.notes, gb.notes):
            for f in ("pos", "kind", "brk", "ex", "firework", "mine", "star", "nostar"):
                if getattr(na, f) != getattr(nb, f):
                    return f"{f} @ {ga.time}: {getattr(na, f)} != {getattr(nb, f)}"
            if not close(na.dur, nb.dur):
                return f"dur @ {ga.time}"
            if len(na.slides) != len(nb.slides):
                return f"slides @ {ga.time}"
            for sa, sb in zip(na.slides, nb.slides):
                if not (close(sa.delay, sb.delay) and close(sa.dur, sb.dur) and sa.brk == sb.brk):
                    return f"slide timing @ {ga.time}"
                if [(s.shape, s.end, s.dir, s.mid) for s in sa.segments] != \
                   [(s.shape, s.end, s.dir, s.mid) for s in sb.segments]:
                    return f"slide shape @ {ga.time}"
    if not close(a.end, b.end):
        return "end"
    return None
