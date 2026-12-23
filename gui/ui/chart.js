// Chart logic without any UI. Notes are immutable: an edit replaces the object, so undo can keep old arrays.
// A note is a simai Note (src/astromapper/simai.py) plus t (seconds from beat 0), beat and broken.
const EPS = 1e-4;
const NEAR = 2e-3;   // closer than this counts as the same instant

const REL_END = { straight: [2, 3, 4, 5, 6], fold: [1, 2, 3, 5, 6, 7], fan: [4], zigzag: [4], edgefold: [1, 2, 3, 4, 5, 6, 7],
  ring: [0, 1, 2, 3, 4, 5, 6, 7], curve: [0, 1, 2, 3, 4, 5, 6, 7], edgecurve: [0, 1, 2, 3, 4, 5, 6, 7] };
const EDGEFOLD = { 1: [6], 2: [6], 3: [6], 4: [2, 6], 5: [2], 6: [2], 7: [2] };   // end -> waypoints, relative to the start

// ---------- tempo map: bpms = [[seconds, beat, bpm], ...]
function segment(bpms, i, x) {
  let s = bpms[0];
  for (const b of bpms) if (b[i] <= x + 1e-9) s = b;
  return s;
}
const beatToSec = (bpms, b) => { const [t, bb, bpm] = segment(bpms, 1, b); return t + (b - bb) * 60 / bpm; };
const secToBeat = (bpms, s) => { const [t, bb, bpm] = segment(bpms, 0, s); return bb + (s - t) * bpm / 60; };

function sameTempo(a, b) {
  const slim = (m) => m.filter((s, i) => !i || Math.abs(s[2] - m[i - 1][2]) > 1e-6);
  const [x, y] = [slim(a), slim(b)];
  return x.length === y.length && x.every((s, i) => Math.abs(s[0] - y[i][0]) < NEAR && Math.abs(s[2] - y[i][2]) < 1e-3);
}

// ---------- notes
const lengthOf = (n) => Math.max(n.dur || 0, ...n.slides.map((s) => s.delay + s.dur));
const endOf = (n) => n.t + lengthOf(n);
const isButton = (n) => n.pos.length === 1 && n.pos !== "C";
const mod8 = (x) => ((x % 8) + 8) % 8;
const turn = (button, k) => mod8(button - 1 + k) + 1;

function sortNotes(notes) { return [...notes].sort((a, b) => a.t - b.t); }

function flatten(chart) {
  return sortNotes(chart.groups.flatMap((g) => g.notes.map((n) => ({ ...n, t: g.time, beat: g.beat, broken: g.broken }))));
}

function toGroups(notes, bpms) {
  const groups = [];
  for (const { t, beat, broken, ...note } of sortNotes(notes)) {
    let g = groups.at(-1);
    if (!g || t - g.time > EPS) groups.push(g = { time: t, beat, bpm: segment(bpms, 0, t)[2], notes: [], broken: false });
    g.notes.push(note);
    g.broken ||= broken;
  }
  return groups;
}

// Moves a note to a beat. Lengths keep their value in beats, so they follow a tempo change.
function retime(n, bpms, beat, from = bpms) {
  const t = beatToSec(bpms, beat);
  const stretch = (at, len, start) => {
    const beats = secToBeat(from, at + len) - secToBeat(from, at), now = beatToSec(bpms, secToBeat(bpms, start) + beats) - start;
    return Math.abs(now - len) < 1e-6 ? len : now;
  };
  return { ...n, t, beat, dur: n.dur && stretch(n.t, n.dur, t), slides: n.slides.map((s) => {
    const delay = stretch(n.t, s.delay, t), dur = stretch(n.t + s.delay, s.dur, t + delay);
    return { ...s, delay, dur, segments: s.segments.map((g) => g.dur == null ? g : { ...g, dur: g.dur * dur / s.dur }) };
  }) };
}

// Turns a note around the ring; slide ends turn with it, so every path stays legal.
function rotate(n, k) {
  if (!k || n.pos === "C") return n;
  const pos = isButton(n) ? String(turn(+n.pos, k)) : n.pos[0] + turn(+n.pos[1], k);
  return { ...n, pos, slides: n.slides.map((s) => ({ ...s, segments: s.segments.map((g) => ({ ...g, end: turn(g.end, k), mid: g.mid && turn(g.mid, k) })) })) };
}

// Adds notes, joining chords that already sit at that instant. A note at the same place and time is replaced.
function addNotes(notes, added) {
  const settled = added.map((a) => {
    const at = notes.find((n) => Math.abs(n.t - a.t) < NEAR);
    return at ? { ...a, t: at.t, beat: at.beat } : a;
  });
  const clash = (n) => settled.some((a) => a.pos === n.pos && Math.abs(a.t - n.t) < NEAR);
  const kept = notes.filter((n) => !clash(n));
  return { notes: sortNotes([...kept, ...settled]), added: settled, replaced: notes.length - kept.length };
}

// ---------- passages, in seconds: [a, b)
const inside = (n, a, b) => n.t >= a - EPS && n.t < b - EPS;
const crossing = (notes, a, b) => notes.filter((n) => [a, b].some((edge) => n.t < edge - EPS && endOf(n) > edge + EPS));
const splice = (notes, incoming, a, b) => sortNotes([...notes.filter((n) => !inside(n, a, b)), ...incoming.filter((n) => inside(n, a, b))]);

// ---------- clips: { range: [beat, beat], name, recipe, notes }, later ones on top of earlier ones and of the base notes.
// A clip keeps the notes outside its range too, so an edge can be dragged back out.
function owner(clips, bpms) {
  const spans = clips.map((c) => [c, ...c.range.map((b) => beatToSec(bpms, b))]).reverse();
  return (t) => spans.find(([, a, b]) => inside({ t }, a, b))?.[0];
}

function compose(base, clips, bpms) {
  const of = owner(clips, bpms);
  return sortNotes([...base.filter((n) => !of(n.t)), ...clips.flatMap((c) => c.notes.filter((n) => of(n.t) === c))]);
}

// Puts an edit of the composed notes back into the layers it touches.
function relayer({ base, clips, bpms, notes: old }, notes) {
  const had = new Set(old), now = new Set(notes), gone = new Set(old.filter((n) => !now.has(n))), fresh = notes.filter((n) => !had.has(n)), of = owner(clips, bpms);
  const edit = (layer, clip) => {
    const added = fresh.filter((n) => of(n.t) === clip);
    return added.length || layer.some((n) => gone.has(n)) ? sortNotes([...layer.filter((n) => !gone.has(n)), ...added]) : layer;
  };
  return { notes, base: edit(base), clips: clips.map((c) => { const own = edit(c.notes, c); return own === c.notes ? c : { ...c, notes: own }; }) };
}

// Cuts the clip at a beat in two, or null on an existing edge. Where there is no clip, the bare chart there becomes two clips.
function razor({ base, clips, bpms }, beat, step) {
  const clip = owner(clips, bpms)(beatToSec(bpms, beat)), halves = (c) => [{ ...c, range: [c.range[0], beat] }, { ...c, range: [beat, c.range[1]] }];
  if (clip) return beat - clip.range[0] < 1e-6 ? null : { base, clips: clips.flatMap((c) => c === clip ? halves(c) : [c]) };
  const last = Math.max(beat + step, Math.ceil(secToBeat(bpms, Math.max(0, ...base.map(endOf))) / 4 - 1e-6) * 4);
  const a = Math.max(0, ...clips.map((c) => c.range[1]).filter((b) => b <= beat + 1e-6)), next = clips.map((c) => c.range[0]).filter((b) => b > beat);
  if (beat - a < 1e-6) return null;
  const range = [a, next.length ? Math.min(...next) : last], span = range.map((b) => beatToSec(bpms, b));
  return { base: base.filter((n) => !inside(n, ...span)), clips: [...clips, ...halves({ range, name: "My chart", recipe: null, notes: base.filter((n) => inside(n, ...span)) })] };
}

// Moves everything from a beat on by some beats, whatever layer it is in. Moving earlier removes what was in between.
// grow is the clip whose edge at that beat opens the space, and fills it.
function ripple({ base, clips, bpms }, beat, by, grow) {
  const cut = beat + Math.min(by, 0), from = beatToSec(bpms, beat) - EPS, until = beatToSec(bpms, cut) - EPS, tiny = 1e-6;
  const move = (notes) => notes.map((n) => retime(n, bpms, n.beat + by));
  return {
    base: sortNotes([...base.filter((n) => n.t < until), ...move(base.filter((n) => n.t >= from))]),
    clips: clips.flatMap((c) => {
      const [a, b] = c.range;
      if (c === grow && by > 0) return [{ ...c, range: [a, b + by], notes: a < beat - tiny ? c.notes : move(c.notes) }];
      if (b <= cut + tiny) return [c];
      return [...(a < cut - tiny ? [{ ...c, range: [a, cut] }] : []), ...(b > beat + tiny ? [{ ...c, range: [Math.max(a, beat) + by, b + by], notes: move(c.notes) }] : [])];
    }),
  };
}

// Smallest passage around [a, b) that no hold or slide in any of the charts crosses.
function expand(charts, a, b) {
  for (;;) {
    const cut = charts.flatMap((notes) => crossing(notes, a, b));
    if (!cut.length) return [a, b];
    a = Math.min(a, ...cut.map((n) => n.t));
    b = Math.max(b, ...cut.map(endOf));
  }
}

// A take's notes on the working chart's clock. When the timing differs, notes keep their place in the audio.
function align(take, takeFirst, bpms, first) {
  const shift = takeFirst - first;
  if (Math.abs(shift) < 5e-4 && sameTempo(take.bpms, bpms)) return { notes: take.notes, exact: true, shift: 0 };
  return { notes: take.notes.map((n) => ({ ...n, t: n.t + shift, beat: secToBeat(bpms, n.t + shift) })), exact: false, shift };
}

// Why a passage cannot be regenerated, or null. The backend repeats these checks.
function inpaintProblem({ a, b, notes, bpms, first, audioLength, slot, level, levels }) {
  const whole = (x) => Math.abs(x - Math.round(x)) < 1e-3, beats = b - a;
  if (!whole(a) || !whole(b)) return "The model works on whole beats.";
  if (beats < 1 || beats > 16.001) return `The model handles 1–16 beats; this is ${Math.round(beats)}.`;
  if (slot > 6 || !levels.includes(level)) return `The model doesn't know level “${level}”.`;
  const [ta, tb] = [beatToSec(bpms, a), beatToSec(bpms, b)];
  if (first + tb > audioLength + 0.01) return "The passage runs past the end of the song.";
  const cut = crossing(notes, ta, tb).length;
  if (cut) return `${cut} hold${cut > 1 ? "s or slides cross" : " or slide crosses"} the edge of the passage.`;
  return null;
}

// ---------- slide shapes
function legalEnds(shape, start) { return REL_END[shape].map((r) => turn(start, r)); }
function legalMids(start, end) { return (EDGEFOLD[mod8(end - start)] ?? []).map((r) => turn(start, r)); }

function makeSegment(shape, dir, start, end) {
  if (!legalEnds(shape, start).includes(end)) end = turn(start, 4);
  return { shape, end, dir, mid: shape === "edgefold" ? legalMids(start, end)[0] : 0, dur: null };
}

// ---------- geometry: unit circle, y up, button 1 at 22.5 degrees clockwise from the top
const polar = (deg, r) => [r * Math.sin(deg * Math.PI / 180), r * Math.cos(deg * Math.PI / 180)];
const buttonAngle = (i) => (i - 1) * 45 + 22.5;

function xy(pos) {
  if (pos === "C") return [0, 0];
  if (pos.length === 1) return polar(buttonAngle(+pos), 1);
  return polar((pos[1] - 1) * 45 + ("DE".includes(pos[0]) ? 0 : 22.5), { A: 0.92, B: 0.5, D: 0.92, E: 0.62 }[pos[0]]);
}

// From a, around a circle in one direction, to b, touching the circle on the way in and out.
function around(a, b, centre, r, cw) {
  const s = cw ? 1 : -1, deg = (p) => Math.atan2(p[0] - centre[0], p[1] - centre[1]) * 180 / Math.PI;
  const open = (p) => Math.acos(Math.min(1, r / Math.hypot(p[0] - centre[0], p[1] - centre[1]))) * 180 / Math.PI;
  const from = deg(a) + s * open(a), to = deg(b) - s * open(b);
  let sweep = ((s * (to - from)) % 360 + 360) % 360;
  if (sweep < 12) sweep += 360;
  const arc = Array.from({ length: 33 }, (_, i) => polar(from + s * sweep * i / 32, r)).map(([x, y]) => [x + centre[0], y + centre[1]]);
  return [a, ...arc, b];
}

function segmentPath(start, s) {
  const a = xy(String(start)), b = xy(String(s.end)), at = buttonAngle(start), cw = s.dir === "cw";
  if (s.shape === "ring") {
    const steps = (cw ? mod8(s.end - start) : mod8(start - s.end)) || 8;
    return Array.from({ length: 33 }, (_, i) => polar(at + (cw ? 1 : -1) * steps * 45 * i / 32, 1));
  }
  if (s.shape === "fold") return [a, [0, 0], b];
  if (s.shape === "edgefold") return [a, xy(String(s.mid)), b];
  if (s.shape === "zigzag") { const k = s.dir === "s" ? -1 : 1; return [a, polar(at + k * 90, 0.4), polar(at - k * 90, 0.4), b]; }
  if (s.shape === "curve") return around(a, b, [0, 0], 0.3827, cw);
  if (s.shape === "edgecurve") return around(a, b, polar(at + (cw ? -112.5 : 112.5), 0.4662), 0.4307, cw);
  return [a, b];
}

function slidePath(n, slide) {
  let cur = +n.pos;
  return slide.segments.flatMap((s) => { const p = segmentPath(cur, s); cur = s.end; return p; });
}

if (typeof module !== "undefined") {
  module.exports = { beatToSec, secToBeat, sameTempo, flatten, toGroups, retime, rotate, addNotes, crossing, splice, expand, align, compose, relayer, razor, ripple,
    inpaintProblem, legalEnds, legalMids, makeSegment, slidePath, xy, endOf, REL_END };
}
