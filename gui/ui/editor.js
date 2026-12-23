// The chart editor. Every change builds a new state from the old one (see commit), so undo just goes back to a kept state
// and a take, a failed job or a rejected candidate can never have touched the working chart.
const TOOLS = [["select", "Select", "Q"], ["tap", "Tap", "W"], ["hold", "Hold", "E"], ["slide", "Slide", "R"], ["touch", "Touch", "T"], ["touch_hold", "Touch hold", "Y"], ["razor", "Razor", "C"]];
const SHAPES = [["Straight", "straight", ""], ["Around, clockwise", "ring", "cw"], ["Around, counter-clockwise", "ring", "ccw"], ["Through the centre", "fold", ""],
  ["Curve, clockwise", "curve", "cw"], ["Curve, counter-clockwise", "curve", "ccw"], ["Edge loop, clockwise", "edgecurve", "cw"], ["Edge loop, counter-clockwise", "edgecurve", "ccw"],
  ["Zigzag S", "zigzag", "s"], ["Zigzag Z", "zigzag", "z"], ["Corner", "edgefold", ""], ["Fan", "fan", ""]];
const BUTTONS = [..."12345678"], SENSORS = ["C", ...[..."ABDE"].flatMap((g) => BUTTONS.map((i) => g + i))];
const LEAD = 4;   // beats heard before and after a candidate
const WORK = { kind: "work" };
const TRACK_COLORS = ["#5db4ff", "#ffbf3c", "#6bd968", "#ff7285", "#4fd6c8", "#ff9a5c", "#c7a5ff", "#e6e07a"], PLAIN = "#cfd2e6";

const ed = {
  folder: null, state: null, saved: null, undo: [], redo: [], takes: [], slot: "5", audioId: null,
  src: WORK, other: null, candidates: [], job: null, inpaintModel: null, fillTouch: true,
  notes: [], tracks: [], clips: [], picked: [], sel: new Set(), range: null, cursor: 0, clipboard: null, tool: "select", length_: 1, shape: SHAPES[0], group: "B", pending: null,
  get chart() { return this.state.charts[this.slot]; },
  get bpms() { return this.chart.bpms; },
  get first() { return this.state.first; },
  get step() { return 4 / $("ed-snap").value; },
  get length() { return audio.duration || (this.notes.at(-1)?.t ?? 0) + 5; },
  get accent() { return SLOT_COLORS[SLOTS[this.slot - 1]?.[0]] ?? "#b983ff"; },
};
const SLOT_COLORS = { easy: "#5db4ff", basic: "#6bd968", advanced: "#ffbf3c", expert: "#ff7285", master: "#b983ff", remaster: "#ecd9ff" };
const edRing = new Ring($("ed-ring")), timeline = new Timeline($("ed-timeline"), ed), tracks = new Tracks($("ed-tracks"), timeline, ed);
edRing.mode = "chart";
edRing.time = () => ed.state ? ed.cursor : 0;

const editing = () => !$("editor").hidden;
const dirty = () => ed.state && (ed.state !== ed.saved.state || ed.takes !== ed.saved.takes);
const slotName = (s) => SLOTS[s - 1]?.[1] ?? "Utage";
const near = (a, b) => Math.abs(a - b) < NEAR;
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const snap = (beat) => Math.max(0, Math.round(beat / ed.step) * ed.step);
const secs = ([a, b]) => [beatToSec(ed.bpms, a), beatToSec(ed.bpms, b)];
const barBeat = (b) => `${Math.floor(b / 4 + 1e-6) + 1}.${+(b - 4 * Math.floor(b / 4 + 1e-6) + 1).toFixed(3)}`;

// ---------- dialogs
function ask(title, content, buttons) {
  const box = $("dialog");
  return new Promise((resolve) => {
    let answer = null;
    const row = el("div", { className: "actions" }, ...buttons.map(([label, value, primary]) =>
      el("button", { textContent: label, className: primary ? "primary" : "", type: primary ? "submit" : "button", onclick: primary ? null : () => { answer = value; box.close(); } })));
    const main = buttons.find((b) => b[2]);
    const form = el("form", { method: "dialog", onsubmit: () => { answer = main[1]; } }, el("h2", { textContent: title }),
      ...[content].flat().map((c) => typeof c === "string" ? el("p", { textContent: c }) : c), row);
    box.replaceChildren(form);
    box.onclose = () => resolve(answer);
    box.showModal();
  });
}

const field = (label, input) => el("label", {}, label, input);
const input = (value, props = {}) => el("input", { value, autocomplete: "off", spellcheck: false, ...props });
const choice = (options, value) => { const s = el("select", {}, ...options.map(([v, t]) => el("option", { value: v, textContent: t }))); s.value = value; return s; };
const levels = (value) => choice([...new Set([...LEVELS, value])].map((l) => [l, l]), value);

// ---------- opening and leaving
async function pickSong(command, path) {
  const r = await bridge(command, { path });
  if (!r.choices) return r;
  const which = choice(r.choices.map((c) => [c, c]), r.choices[0]);
  return await ask("This file holds several songs", field("Song", which), [["Cancel", false], ["Open", true, true]]) ? bridge(command, { path, song: which.value }) : null;
}

const openInEditor = guard(async (path, slot) => {
  if (running) throw "Wait for the current job to finish, or cancel it.";
  toast("Opening…");
  const song = await pickSong("open", path);
  if (song) enter(song, slot, song.resumed ? "Continuing your earlier edit of this song." : "This is a copy. The original stays as it is.");
});

// 0.2.0 only logged where passages went. Those become clips with nothing underneath.
function layered(chart, saved, history) {
  if (saved) return { ...chart, base: saved.base, clips: saved.clips, notes: compose(saved.base, saved.clips, chart.bpms) };
  const of = owner(history, chart.bpms);
  return { ...chart, base: chart.notes.filter((n) => !of(n.t)), clips: history.map((h) => ({ range: h.range, name: h.name, recipe: h.recipe, notes: chart.notes.filter((n) => of(n.t) === h) })) };
}

function enter(song, slot, message) {
  const charts = {};
  for (const [s, c] of Object.entries(song.charts)) charts[s] = c.error ? { ...c, bpms: [[0, 0, 120]], notes: [], base: [], clips: [] }
    : layered({ level: c.level, des: c.des, bpms: c.bpms, end: c.end, notes: flatten(c), flags: c.flags }, song.layers?.[s], song.history.filter((h) => h.slot === +s));
  const slots = Object.keys(charts);
  Object.assign(ed, { folder: song.folder, audioId: song.audioId, undo: [], redo: [], takes: song.takes, src: WORK, other: null, candidates: [], range: null, picked: [], cursor: 0,
    slot: slots.includes(String(slot)) ? String(slot) : slots.find((s) => !charts[s].error) ?? slots[0],
    state: { title: song.title, artist: song.artist, first: song.first, charts } });
  ed.saved = { state: ed.state, takes: ed.takes };
  ed.sel = new Set();
  view("idle", $("centre-big").textContent, $("centre-small").textContent);
  $("editor").hidden = false;
  audio.src = song.audio ? convertFileSrc(song.audio) : "";
  audio.volume = +$("ed-volume").value;
  audio.playbackRate = +$("ed-rate").value;
  setTool("select");
  timeline.left = -0.3;
  timeline.peaks = null;
  if (song.audio) timeline.loadWave(audio.src).catch((e) => toast(`No waveform: ${e.message}`));
  refresh();
  if (song.detached) toast("This chart was changed outside the editor, so its clips were merged into it.");
  else if (message) toast(message);
}

async function mayLeave() {
  if (dirty()) {
    const r = await ask("Save your changes?", `“${ed.state.title}” has unsaved edits.`, [["Cancel", null], ["Don't save", "drop"], ["Save", "save", true]]);
    if (!r || (r === "save" && !await save())) return false;
  }
  if (ed.job) await invoke("cancel");
  return true;
}

async function leave() {
  if (!await mayLeave()) return;
  audio.pause();
  audio.playbackRate = 1;
  audio.volume = +$("volume").value;
  $("editor").hidden = true;
  setSlot(document.querySelector("[name=slot]:checked").value);
  ed.state = null;
  await setup();
  tab("library");
}

async function save() {
  const { state, takes } = ed, before = ed.saved.state.charts, charts = {}, layers = {};
  for (const [s, c] of Object.entries(state.charts)) {
    if (c.error) continue;   // could not be read, so it is left exactly as it is
    const same = before[s] && before[s].notes === c.notes && before[s].bpms === c.bpms;
    charts[s] = { level: c.level, des: c.des, chart: same ? null : { bpms: c.bpms, end: c.end, groups: toGroups(c.notes, c.bpms) } };
    // shortcut: every clip stores its whole take so it can be trimmed back out, share them by reference if editor.json gets slow
    if (c.clips.length) layers[s] = { base: c.base, clips: c.clips };
  }
  const plain = takes.map((t) => ({ ...t, charts: Object.fromEntries(Object.entries(t.charts).map(([s, c]) => [s, { level: c.level, text: c.text }])) }));
  $("ed-state").textContent = "Saving…";
  try {
    const r = await bridge("save", { folder: ed.folder, title: state.title, artist: state.artist, first: state.first, charts, takes: plain, history: [], layers });
    ed.saved = { state, takes };
    ed.flags = r.flags;
    renderBar();
    return true;
  } catch (e) {
    renderBar();
    toast(`Not saved: ${e}`);
    return false;
  }
}

const exportChart = guard(async () => {
  if (dirty() && !await save()) return;
  const name = ed.state.title.replace(/[<>:"/\\|?*]/g, "_");
  const dest = await dialog.save({ defaultPath: `${name}.adx`, filters: [{ name: "AstroDX chart", extensions: ["adx"] }] });
  if (!dest) return;
  await bridge("pack", { folder: ed.folder, dest });
  toast("Exported with every difficulty, the audio, cover and video.");
});

// ---------- state
function commit(patch, chartPatch, sel = []) {
  ed.undo.push(ed.state);
  ed.redo = [];
  ed.state = { ...ed.state, ...patch };
  if (chartPatch) {
    const next = { ...ed.chart, ...chartPatch };
    if (chartPatch.clips) next.notes = compose(next.base, next.clips, next.bpms);
    else if (chartPatch.notes) Object.assign(next, relayer(ed.chart, chartPatch.notes));
    ed.state.charts = { ...ed.state.charts, [ed.slot]: next };
  }
  ed.sel = new Set(sel);
  refresh();
}

function travel(from, to) {
  if (!from.length) return;
  to.push(ed.state);
  ed.state = from.pop();
  if (!ed.state.charts[ed.slot]) ed.slot = Object.keys(ed.state.charts)[0];
  const now = new Set(ed.chart.notes);
  ed.sel = new Set([...ed.sel].filter((n) => now.has(n)));
  ed.src = WORK;
  refresh();
}
const undo = () => travel(ed.undo, ed.redo), redo = () => travel(ed.redo, ed.undo);

function writable() {
  if (ed.chart.error) toast("This difficulty could not be read, so it can't be edited. It is exported unchanged.");
  else if (ed.src !== WORK) toast("You're listening to another version. Switch to “My chart” to edit.");
  else return true;
  return false;
}

// ---------- what is being listened to
const takeNotes = (take) => {
  const c = take.charts[ed.slot];
  if (!c || c.error) return null;
  c.notes ??= flatten(c);
  return align(c, take.first, ed.bpms, ed.first);
};

function heard() {
  const { src } = ed, work = ed.chart.notes;
  if (src.kind === "take") return takeNotes(src.take)?.notes ?? [];
  if (src.kind === "candidate") return splice(work, src.notes, ...secs([src.a, src.b]));
  return work;
}

const isHeard = (src) => ed.src === src || (src.take && ed.src.take === src.take);

function listenTo(src) {
  if (src !== WORK) ed.other = src;
  if (src.kind === "candidate") ed.range = [src.a, src.b];
  ed.src = src;
  ed.sel = new Set();
  ed.pending = null;
  refresh();
}

function refresh() {
  if (ed.src.kind === "take" && !takeNotes(ed.src.take)) ed.src = WORK;
  ed.notes = heard();
  ed.picked = ed.picked.filter((c) => ed.chart.clips.includes(c));
  document.body.dataset.slot = SLOTS[ed.slot - 1]?.[0] ?? "remaster";
  edRing.load(ed.notes);
  hits = [...new Set(ed.notes.map((n) => n.t + ed.first))];
  resetTicks();
  renderBar();
  renderSources();
  renderPassage();
  renderInspector();
}

// ---------- editing: these are also what the timeline and the tracks call
Object.assign(ed, {
  work() { ed.listen(WORK); },
  listen(src) { if (!isHeard(src)) listenTo(src); },
  previewDrop(track, delta) {
    if (!isHeard(track.src) || ed.chart.error) return null;
    const { color, notes } = track;
    if (track.range) return { color, notes, ranges: [track.range], blocked: stale(track.src) };
    if (!ed.range) return null;
    const [start, end] = ed.range, by = delta ? Math.max(-start, magnet([start, end], delta)) : 0;
    const { name, recipe } = track.src.take;
    return { by, ...stage([shiftClip({ range: [start, end], name, recipe, notes }, by)]) };
  },

  pick(clips) { ed.sel = new Set(); ed.picked = clips; renderInspector(); },
  // edge: 0 or 1 to trim that end, null to move every picked clip. Null when nothing changes.
  dragClip(clip, edge, delta, rippling) {
    const [a, b] = clip.range;
    if (edge == null) return moveClips(magnet([a, b], delta, ed.picked));
    const to = clip.range[edge] + magnet([clip.range[edge]], delta, [clip]), end = edge ? Math.max(a + ed.step, to) : Math.max(0, Math.min(b - ed.step, to));
    if (Math.abs(end - clip.range[edge]) < 1e-6) return null;
    if (!rippling) return stage([{ ...clip, range: edge ? [a, end] : [end, b] }], [clip]);
    const by = edge ? end - b : a - end, beat = edge ? b : Math.max(a, end), next = ripple(ed.chart, beat, by, clip), range = [a, b + by];
    const own = next.clips.findLast((c) => c.range.every((x, i) => Math.abs(x - range[i]) < 1e-6)), span = secs(range);
    return { next, picked: [own], ranges: [range], color: colorOf(own), chart: compose(next.base, next.clips, ed.bpms), notes: own.notes.filter((n) => inside(n, ...span)),
      blocked: crossing(ed.chart.notes, ...secs([beat + Math.min(by, 0), beat])).length + crossing(own.notes, ...span).length > 0 };
  },
  placeClip(drop) {
    if (!drop || !writable()) return;
    if (drop.blocked) return toast("That would cut a hold or slide. Try another edge or place.");
    lay(drop.next, drop.picked);
  },
  // Takes the picked clips, or else the marked passage, out of the song and pulls everything after it earlier.
  rippleDelete() {
    if (!writable()) return;
    const spans = [];
    for (const [a, b] of (ed.picked.length ? ed.picked.map((c) => c.range) : ed.range ? [ed.range] : []).toSorted((x, y) => x[0] - y[0])) {
      const last = spans.at(-1);
      if (last && a <= last[1]) last[1] = Math.max(last[1], b); else spans.push([a, b]);
    }
    if (!spans.length) return toast("Pick a clip or mark a passage first.");
    if (spans.some((s) => crossing(ed.chart.notes, ...secs(s)).length)) return toast("A hold or slide runs across the edge, so this can't be closed up.");
    ed.range = null;
    lay(spans.reduceRight((chart, [a, b]) => ({ ...chart, ...ripple(chart, b, a - b) }), ed.chart));
    toast("Everything after it moved earlier, so check it against the music. Undo brings it back.");
  },
  razor(at) {
    if (!writable()) return;
    const beat = snap(at), t = beatToSec(ed.bpms, beat);
    if (crossing(ed.chart.notes, t, t).length) return toast("A hold or slide runs through here. Cut before or after it.");
    const cut = razor(ed.chart, beat, ed.step);
    if (cut) lay(cut, cut.clips.filter((c) => c.range[0] === beat && !ed.chart.clips.includes(c)));
  },

  use(drop) {
    if (ed.chart.error) return writable();
    if (ed.src.kind === "candidate") accept(ed.src);
    else if (ed.src === WORK) toast("Pick a track first. Its passage then replaces the one in your chart.");
    else if (!ed.range) toast("Drag along the track to pick a passage first.");
    else useTake(drop);
  },

  select(notes) { ed.picked = []; ed.sel = new Set(notes); renderInspector(); },
  toggle(n) { ed.picked = []; if (!ed.sel.delete(n)) ed.sel.add(n); renderInspector(); },
  remove(n) { if (writable()) commit({}, { notes: ed.chart.notes.filter((m) => m !== n) }); },

  add(notes) {
    if (!notes.length || !writable()) return;
    const r = addNotes(ed.chart.notes, notes);
    commit({}, { notes: r.notes }, r.added);
    if (r.replaced) toast(`Replaced ${plural(r.replaced, "note")} in the same place. Undo brings ${r.replaced === 1 ? "it" : "them"} back.`);
  },

  replace(old, fresh) {
    if (!fresh?.length || !writable()) return;
    const gone = new Set(old), r = addNotes(ed.chart.notes.filter((n) => !gone.has(n)), fresh);
    commit({}, { notes: r.notes }, r.added);
    if (r.replaced) toast(`Replaced ${plural(r.replaced, "note")} in the same place.`);
  },

  // The grabbed note lands on the grid and the others keep their distance to it.
  shifted(dt, turns, anchor) {
    const notes = [...ed.sel], beat = snap(secToBeat(ed.bpms, anchor.t + dt));
    const by = Math.max(near(anchor.t + dt, anchor.t) ? 0 : beat - anchor.beat, -Math.min(...notes.map((n) => n.beat)));
    return notes.map((n) => rotate(by ? retime(n, ed.bpms, n.beat + by) : n, turns));
  },

  resized(n, beat) {
    const end = beatToSec(ed.bpms, Math.max(snap(beat), n.beat + ed.step));
    return { ...n, dur: end - n.t };
  },

  // pos is a button, or "9" for the timeline's touch lane
  drawn(pos, from, to) {
    const beat = snap(from), long = ["hold", "touch_hold"].includes(ed.tool) && Math.abs(to - from) > ed.step / 2 ? Math.max(ed.step, snap(to) - beat) : ed.length_;
    const touch = ed.tool.startsWith("touch");
    if (touch !== (pos === "9")) { toast(touch ? "Touch notes go in the bottom lane, or on the ring." : "Pick a touch tool for this lane."); return null; }
    return newNote(pos === "9" ? "C" : pos, beat, long);
  },

  setRange(a, b) {
    if (ed.src.kind === "candidate") ed.work();
    ed.picked = [];
    if (a == null) ed.range = null;
    else {
      const start = snap(a), end = Math.max(start + ed.step, snap(b));
      if (ed.range?.[0] === start && ed.range[1] === end) return;
      ed.range = [start, end];
      const [x, y] = secs(ed.range);
      ed.sel = new Set(ed.notes.filter((n) => inside(n, x, y)));
    }
    renderPassage();
    renderInspector();
  },

  seek(t) {
    ed.cursor = Math.max(-ed.first, t - ed.first);
    if (audio.paused && ed.cursor >= 0) ed.cursor = beatToSec(ed.bpms, snap(secToBeat(ed.bpms, ed.cursor)));
    audio.currentTime = ed.first + ed.cursor;
  },

  setZoom(z, anchor) {
    $("ed-zoom").value = z;
    timeline.setZoom(2 ** $("ed-zoom").value, anchor ?? ed.first + ed.cursor);
  },
});

// How many beats a drag moves these edges: onto the edge of another clip within 8 pixels, or else along the grid.
function magnet(edges, delta, moving = []) {
  const off = (by) => Math.abs(beatToSec(ed.bpms, edges[0] + by) - beatToSec(ed.bpms, edges[0] + delta)) * timeline.zoom;
  const pulls = ed.chart.clips.filter((c) => !moving.includes(c)).flatMap((c) => c.range.flatMap((to) => edges.map((e) => to - e))).filter((by) => off(by) < 8);
  return pulls.sort((x, y) => off(x) - off(y))[0] ?? snap(edges[0] + delta) - edges[0];
}

const shiftClip = (c, by, from = ed.bpms) => by || from !== ed.bpms ? { ...c, range: c.range.map((b) => b + by), notes: c.notes.map((n) => retime(n, ed.bpms, n.beat + by, from)) } : c;

function moveClips(beats) {
  const old = ed.chart.clips.filter((c) => ed.picked.includes(c)), by = Math.max(beats, -Math.min(...old.map((c) => c.range[0])));
  return old.length && Math.abs(by) > 1e-6 ? stage(old.map((c) => shiftClip(c, by)), old) : null;
}

// How the chart would look with these clips on top, instead of the old ones.
function stage(clips, old = []) {
  const rest = ed.chart.clips.filter((c) => !old.includes(c)), chart = compose(ed.chart.base, rest, ed.bpms);
  return { next: { clips: [...rest, ...clips] }, picked: clips, chart, ranges: clips.map((c) => c.range), color: colorOf(clips[0]), notes: compose([], clips, ed.bpms),
    blocked: clips.some((c) => crossing(chart, ...secs(c.range)).length + crossing(c.notes, ...secs(c.range)).length > 0) };
}

function lay({ base = ed.chart.base, clips }, picked = []) {
  ed.picked = picked;
  commit({}, { base, clips });
  if (clips.some((c) => crossing(ed.chart.notes, ...secs(c.range)).length)) toast("A hold or slide now runs across the edge of a clip.");
}

function newNote(pos, beat, beats = ed.length_, end = null) {
  const kind = ["select", "razor"].includes(ed.tool) ? "tap" : ed.tool, bpms = ed.bpms, t = beatToSec(bpms, beat), after = (b) => beatToSec(bpms, beat + b) - t;
  const n = { pos, kind, brk: false, ex: false, firework: false, mine: false, star: "", nostar: "", dur: null, slides: [], t, beat, broken: false };
  if (kind.endsWith("hold")) n.dur = after(beats);
  if (kind === "slide") {
    const [, shape, dir] = ed.shape;
    n.slides = [{ delay: after(1), dur: after(1 + beats) - after(1), brk: false, segments: [makeSegment(shape, dir, +pos, end ?? turn(+pos, 4))] }];
  }
  return n;
}

// Adds a note at the cursor, or removes the one that is there.
function place(pos, end) {
  if (!writable()) return;
  const beat = snap(secToBeat(ed.bpms, ed.cursor)), t = beatToSec(ed.bpms, beat);
  const there = ed.chart.notes.find((n) => n.pos === pos && near(n.t, t));
  if (there && !end) return ed.remove(there);
  ed.add([newNote(pos, beat, ed.length_, end)]);
}

// Slides take two positions: where the star starts and where it ends.
function enterButton(b) {
  if (ed.tool !== "slide") return place(b);
  if (!ed.pending) { ed.pending = b; return renderTools(); }
  const start = ed.pending, legal = legalEnds(ed.shape[1], +start);
  ed.pending = null;
  renderTools();
  if (!legal.includes(+b)) return toast(`${ed.shape[0]} from ${start} can end on ${legal.sort().join(", ")}.`);
  place(start, +b);
}

const copy = () => {
  if (!ed.sel.size && ed.picked.length) {
    const clips = ed.chart.clips.filter((c) => ed.picked.includes(c));
    ed.clipboard = { clips, bpms: ed.bpms, from: Math.min(...clips.map((c) => c.range[0])) };
    return toast(`Copied ${plural(clips.length, "clip")}.`);
  }
  if (!ed.sel.size) return;
  const notes = [...ed.sel];
  ed.clipboard = { notes, bpms: ed.bpms, from: ed.range && notes.every((n) => inside(n, ...secs(ed.range))) ? ed.range[0] : Math.min(...notes.map((n) => n.beat)) };
  toast(`Copied ${plural(notes.length, "note")}.`);
};
const paste = () => {
  if (!ed.clipboard) return;
  const { notes, clips, bpms, from } = ed.clipboard, at = snap(secToBeat(ed.bpms, ed.cursor));
  if (clips) return ed.placeClip(stage(clips.map((c) => ({ ...shiftClip(c, at - from, bpms) }))));
  ed.add(notes.map((n) => retime(n, ed.bpms, at + n.beat - from, bpms)));
};
const removeSelected = () => {
  if (!(ed.sel.size || ed.picked.length) || !writable()) return;
  if (ed.sel.size) commit({}, { notes: ed.chart.notes.filter((n) => !ed.sel.has(n)) });
  else lay({ clips: ed.chart.clips.filter((c) => !ed.picked.includes(c)) });
};
const change = (fn) => ed.replace([...ed.sel], [...ed.sel].map(fn));
const nudge = (beats) => { if (ed.picked.length) ed.placeClip(moveClips(beats)); else if (ed.sel.size && Math.min(...[...ed.sel].map((n) => n.beat)) + beats >= -1e-6) change((n) => retime(n, ed.bpms, n.beat + beats)); };
const flag = (key, ok) => { const all = [...ed.sel].filter(ok); if (all.length) { const on = !all.every((n) => n[key]); change((n) => ok(n) ? { ...n, [key]: on } : n); } };

function step(dir, extend) {
  const b = secToBeat(ed.bpms, ed.cursor), k = b / ed.step, to = Math.max(0, (dir > 0 ? Math.floor(k + 1.001) : Math.ceil(k - 1.001)) * ed.step);
  if (extend) { ed.anchor ??= b; ed.setRange(Math.min(ed.anchor, to), Math.max(ed.anchor, to)); } else ed.anchor = null;
  ed.seek(ed.first + beatToSec(ed.bpms, to));
  timeline.reveal(ed.first + ed.cursor);
}

// ---------- splicing
// Grows the passage to whole holds and slides, on the grid, across the working chart and what would replace it.
function grow(...charts) {
  let [a, b] = ed.range;
  for (;;) {
    const [x, y] = expand(charts, ...secs([a, b])).map((t) => secToBeat(ed.bpms, t));
    const next = [Math.max(0, Math.floor(x / ed.step + 1e-3) * ed.step), Math.ceil(y / ed.step - 1e-3) * ed.step];
    if (next[0] === a && next[1] === b) return next;
    [a, b] = next;
  }
}

async function offerGrow(count, charts) {
  const next = grow(...charts);
  const ok = await ask(`${plural(count, "hold or slide").replace("hold or slides", "holds or slides")} would be cut`,
    `Something is still held or sliding at the edge of this passage. Growing it to ${barBeat(next[0])} – ${barBeat(next[1])} keeps every action whole. Nothing is replaced yet, so you can listen first.`,
    [["Cancel", false], ["Grow the passage", true, true]]);
  if (ok) ed.setRange(...next);
}

const useTake = guard(async (drop) => {
  const { take } = ed.src, chart = ed.chart, incoming = takeNotes(take), range = drop?.ranges[0] ?? ed.range, [a, b] = secs(range), work = chart.notes;
  const cut = crossing(work, a, b).length + crossing(incoming.notes, ...secs(ed.range)).length;
  if (cut && drop?.by) return toast("That overwrite would cut a hold or slide. Trim the source or move the drop.");
  if (cut) return offerGrow(cut, [work, incoming.notes]);
  const doubts = [];
  if (!incoming.exact) doubts.push(`Its timing differs${Math.abs(incoming.shift) >= 5e-4 ? ` (first beat ${Math.round(Math.abs(incoming.shift) * 1000)} ms ${incoming.shift > 0 ? "later" : "earlier"})` : " (another BPM)"}. Notes may be off your beat grid.`);
  if (take.audio !== ed.audioId) doubts.push("It was made for a different audio file, so it may not line up with this one.");
  if (doubts.length && !await ask("This take doesn't match your chart's timing", doubts, [["Cancel", false], ["Use it anyway", true, true]])) return;
  if (ed.chart !== chart) return;
  const { next, picked, notes } = drop ?? stage([{ range, name: take.name, recipe: take.recipe, notes: incoming.notes }]), out = work.filter((n) => inside(n, a, b)).length;
  ed.range = range;
  ed.src = WORK;
  lay(next, picked);
  toast(`Covered ${plural(out, "note")} with ${notes.length} from “${take.name}”.`);
});

// ---------- takes
const importTakes = guard(async (paths) => {
  for (const p of [paths ?? []].flat()) {
    const take = await pickSong("import_take", p);
    if (!take || !editing()) continue;
    ed.takes = [...ed.takes, take];
    if (!take.charts[ed.slot]) toast(`“${take.name}” has no ${slotName(ed.slot)} chart. It shows up under its own difficulties.`);
    refresh();
  }
});

async function editorJob(label, command, request) {
  if (running) throw "Something is already running.";
  const token = ed.job = {}, folder = ed.folder;
  running = true;
  log = [];
  $("ed-job").hidden = false;
  $("ed-job-text").textContent = label;
  $("ed-progress").removeAttribute("value");
  onStep = (line) => { const m = line.match(/^window (\d+)\/(\d+)/) ?? line.match(/^(\d+)%()\|/); if (m) $("ed-progress").value = m[1] / (m[2] || 100); };
  renderPassage();
  try {
    const r = JSON.parse(await invoke("bridge_job", { command, request }));
    return ed.job === token && ed.folder === folder && editing() ? r : null;
  } catch (e) {
    if (e !== "cancelled") throw failure(e);
    toast("Cancelled. Your chart is unchanged.");
    return null;
  } finally {
    running = false;
    ed.job = null;
    onStep = () => {};
    $("ed-job").hidden = true;
    if (ed.state) renderPassage();
  }
}

const generateTracks = guard(async () => {
  const list = models.filter((m) => !m.inpaint);
  if (!list.length) return getModels([FIRST_MODEL]);
  const host = el("div", { className: "picker" }), pick = modelPicker(host, list, list[0].path);
  const seed = input(Math.floor(Math.random() * 100000), { type: "number", min: 0, step: 1 }), variety = input(0.9, { type: "number", min: 0.1, max: 2, step: 0.05 });
  const touch = el("input", { type: "checkbox", checked: true }), versions = input(3, { type: "number", min: 1, max: 8, step: 1 }), apart = el("input", { type: "checkbox" });
  const split = el("label", { className: "switch", hidden: true }, apart, el("i"), el("span", { textContent: "Separate tracks for each model, no blending" }));
  host.addEventListener("click", () => { split.hidden = !pick.value().includes(","); });
  if (!await ask(`Generate ${slotName(ed.slot)} ${ed.chart.level} tracks`, ["Whole new charts on this song's timing, stacked under yours.", host, split,
    el("div", { className: "triple" }, field("Versions", versions), field("First seed", seed), field("Variety", variety)), el("label", { className: "switch" }, touch, el("i"), el("span", { textContent: "Touch notes" }))],
    [["Cancel", false], ["Generate", true, true]])) return;
  const chosen = pick.value();
  if (!chosen) return toast("Pick at least one model.");
  const recipes = apart.checked ? chosen.split(",").map((m) => m.split("@")[0]) : [chosen], from = Math.max(0, Math.floor(+seed.value));
  const queue = Array.from({ length: Math.min(8, Math.max(1, Math.floor(+versions.value))) }, (_, i) => recipes.map((checkpoint) => ({ checkpoint, seed: from + i }))).flat();
  const request = { folder: ed.folder, bpms: ed.bpms, first: ed.first, slot: +ed.slot, level: ed.chart.level, touch: touch.checked, temperature: +variety.value || 0.9 };
  for (const [i, version] of queue.entries()) {
    const take = await editorJob(queue.length > 1 ? `Generating track ${i + 1} of ${queue.length}` : "Generating a track", "take", { ...request, ...version });
    if (!take) return;
    take.name = `${recipeName(take.recipe)} · seed ${take.recipe.seed}`;
    ed.takes = [...ed.takes, take];
    refresh();
  }
  toast(`${plural(queue.length, "track")} ready. Click one to hear it.`);
});

// ---------- inpainting
const fillProblem = () => inpaintProblem({ a: ed.range[0], b: ed.range[1], notes: ed.chart.notes, bpms: ed.bpms, first: ed.first, audioLength: audio.duration || 0,
  slot: +ed.slot, level: ed.chart.level, levels: LEVELS });
const passageNotes = (c, notes) => notes.filter((n) => inside(n, ...secs([c.a, c.b])));

const inpaint = guard(async () => {
  const { chart, slot, first } = ed, [a, b] = ed.range.map(Math.round), seed = Math.floor(Math.random() * 100000);
  const r = await editorJob("Writing a new passage", "fill", { folder: ed.folder, chart: { bpms: chart.bpms, end: chart.end, groups: toGroups(chart.notes, chart.bpms) },
    first, slot: +slot, level: chart.level, start: a, end: b, touch: ed.fillTouch, checkpoint: ed.inpaintModel, seed });
  if (!r) return;
  const c = { kind: "candidate", slot, a, b, first, bpms: chart.bpms, notes: flatten(r), recipe: r.recipe };
  c.base = passageNotes(c, chart.notes);
  ed.candidates = [...ed.candidates, c];
  if (ed.slot !== slot) return toast(`A new passage for ${slotName(slot)} is ready.`);
  audition(c);
});

function audition(c) {
  ed.range = [c.a, c.b];
  $("ed-loop").checked = true;
  listenTo(c);
  ed.cursor = loopSpan()[0] - ed.first;
  audio.currentTime = loopSpan()[0];
  timeline.reveal(audio.currentTime);
  if (audio.paused) playEditor();
}

// The candidate was written for the notes that were there; it never replaces anything newer.
function stale(c) {
  const now = passageNotes(c, ed.chart.notes);
  return c.bpms !== ed.bpms || c.first !== ed.first || now.length !== c.base.length || now.some((n, i) => n !== c.base[i]) || crossing(ed.chart.notes, ...secs([c.a, c.b])).length > 0;
}

function accept(c) {
  if (stale(c)) return toast("You changed this passage after asking for it, so it wasn't replaced. Discard this one and try again.");
  const clip = { range: [c.a, c.b], name: "Inpainted", recipe: c.recipe, notes: c.notes };
  ed.candidates = ed.candidates.filter((x) => x.slot !== c.slot || x.b <= c.a || x.a >= c.b);
  ed.src = WORK;
  ed.other = null;
  lay({ clips: [...ed.chart.clips, clip] }, [clip]);
  toast("Accepted. Undo brings the old passage back.");
}

function discard(c) {
  ed.candidates = ed.candidates.filter((x) => x !== c);
  if (ed.other === c) ed.other = null;
  listenTo(WORK);
}

// ---------- playback
function loopSpan() {
  if (!$("ed-loop").checked || !ed.range) return null;
  const c = ed.src.kind === "candidate" ? ed.src : null, [a, b] = c ? [Math.max(0, c.a - LEAD), c.b + LEAD] : ed.range;
  return secs([a, b]).map((t) => t + ed.first);
}

function playEditor() {
  const span = loopSpan();
  if (audio.paused && span && (audio.currentTime < span[0] - 0.01 || audio.currentTime >= span[1] - 0.02)) audio.currentTime = span[0];
  playPause();
}

function frame() {
  requestAnimationFrame(frame);
  if (!editing() || !ed.state) return;
  if (!audio.paused) {
    const span = loopSpan();
    let now = audio.currentTime;
    if (span && now >= span[1]) { audio.currentTime = now = span[0]; resetTicks(); }
    const until = Math.min(now + 0.08 * audio.playbackRate, span ? span[1] : Infinity);
    while (nextHit < hits.length && hits[nextHit] < until) {
      if ($("ed-ticks").checked) tick((hits[nextHit] - now) / audio.playbackRate);
      nextHit++;
    }
    ed.cursor = now - ed.first;
    if (!timeline.drag && !tracks.drag) timeline.reveal(now, true);
  }
  edRing.paused = audio.paused;
  const now = ed.first + ed.cursor, beat = secToBeat(ed.bpms, ed.cursor);
  $("ed-clock").textContent = `${Math.floor(now / 60)}:${(now % 60).toFixed(2).padStart(5, "0")}  ·  bar ${beat < 0 ? "–" : barBeat(beat)}`;
  timeline.draw();
  tracks.draw();
}

// ---------- panels
function renderBar() {
  $("ed-title").textContent = ed.state.title;
  const flags = ed.flags?.[ed.slot] ?? ed.chart.flags ?? {}, count = Object.values(flags).reduce((a, b) => a + b, 0);
  $("ed-state").textContent = dirty() ? "Unsaved changes" : count ? `Saved · ${plural(count, "spot")} worth a play-test` : "Saved";
  $("ed-state").title = Object.entries(flags).map(([k, n]) => `${n}× ${FLAGS[k] ?? k}`).join("\n");
  $("ed-undo").disabled = !ed.undo.length;
  $("ed-redo").disabled = !ed.redo.length;
  const used = Object.keys(ed.state.charts);
  $("ed-slots").replaceChildren(...used.map((s) => {
    const b = el("button", { textContent: `${slotName(s)} ${ed.state.charts[s].level}`, onclick: () => { if (s !== ed.slot) { ed.slot = s; ed.candidates.includes(ed.src) && (ed.src = WORK); ed.other = null; ed.range = null; listenTo(ed.src); } } });
    b.dataset.slot = SLOTS[s - 1]?.[0] ?? "remaster";
    b.setAttribute("aria-pressed", s === ed.slot);
    return b;
  }), ...(SLOTS.some((_, i) => !used.includes(String(i + 1))) ? [el("button", { textContent: "+", title: "Add a difficulty", onclick: addDifficulty })] : []));
}

const addDifficulty = guard(async () => {
  const free = SLOTS.map(([, name], i) => [String(i + 1), name]).filter(([s]) => !ed.state.charts[s]), slot = choice(free, free[0][0]), level = levels("12");
  if (!await ask("Add a difficulty", ["Starts empty, on the same timing.", el("div", { className: "pair" }, field("Difficulty", slot), field("Level", level))], [["Cancel", false], ["Add", true, true]])) return;
  const { bpms } = ed;
  ed.src = WORK;
  commit({ charts: { ...ed.state.charts, [slot.value]: { level: level.value, des: "", bpms, end: null, notes: [], base: [], clips: [] } } });
  ed.slot = slot.value;
  refresh();
});

// A take keeps its colour in the chart it was spliced into, also after it is renamed.
const sameRecipe = (a, b) => a.recipe ? JSON.stringify(a.recipe) === JSON.stringify(b.recipe) : a.name === b.name;
const colorOf = (x) => { const i = ed.takes.findIndex((t) => sameRecipe(t, x)); return i < 0 ? PLAIN : TRACK_COLORS[i % TRACK_COLORS.length]; };

function renderSources() {
  const fill = (b, name, detail, src) => { b.replaceChildren(el("b", { textContent: name }), el("small", { textContent: detail })); b.onclick = () => { listenTo(src); timeline.canvas.focus({ preventScroll: true }); }; b.setAttribute("aria-current", !!isHeard(src)); return b; };
  ed.tracks = [];
  const row = (src, name, detail, notes, extra) => {
    const color = src.take ? colorOf(src.take) : PLAIN, li = el("li", {}, fill(el("button"), name, detail, src), ...extra);
    li.style.setProperty("--track", color);
    ed.tracks.push({ src, notes, color, range: src.take ? null : [src.a, src.b], heard: isHeard(src) });
    return li;
  };
  const small = (text, label, onclick) => el("button", { className: "mini", textContent: text, title: label, ariaLabel: label, onclick });
  const here = ed.takes.filter((t) => t.charts[ed.slot]), hidden = ed.takes.length - here.length;
  fill($("ed-work"), "My chart", `${plural(ed.chart.notes.length, "note")} · the one you export`, WORK);
  $("ed-sources").replaceChildren(
    ...ed.candidates.filter((c) => c.slot === ed.slot).map((c) => row(c, `Rewrite · seed ${c.recipe.seed}`, `${barBeat(c.a)} – ${barBeat(c.b)} · ${recipeName(c.recipe)}`, c.notes, [small("×", "Discard this rewrite", () => discard(c))])),
    ...here.map((take) => {
      const c = take.charts[ed.slot], timing = c.error ? null : takeNotes(take);
      const li = row({ kind: "take", take }, take.name, c.error ? "Could not be read" : `${plural(timing.notes.length, "note")} · level ${c.level}${timing.exact ? "" : " · different timing"}`, timing?.notes ?? [],
        [small("✎", `Rename ${take.name}`, guard(async () => {
          const name = input(take.name);
          if (await ask("Rename take", [field("Name", name), el("p", { className: "recipe", textContent: recipeText(take.recipe) })], [["Cancel", false], ["Rename", true, true]]) && name.value.trim()) swapTake(take, { ...take, name: name.value.trim() });
        })), small("×", `Remove ${take.name}`, guard(async () => {
          if (await ask(`Remove “${take.name}”?`, "It leaves this project. The file it came from is not touched.", [["Cancel", false], ["Remove", true, true]])) swapTake(take);
        }))]);
      li.title = recipeText(take.recipe);
      return li;
    }), ...(hidden ? [el("li", { className: "hint", textContent: `${plural(hidden, "take")} without a ${slotName(ed.slot)} chart` })] : []));
  $("ed-no-tracks").hidden = $("ed-sources").childElementCount > 0;
  $("ed-tracks").style.height = `${ed.tracks.length * TRACK}px`;
  const used = ed.chart.clips;
  ed.clips = used.map((clip) => ({ clip, color: colorOf(clip) }));
  $("ed-history").replaceChildren(...(used.length ? [el("h3", { textContent: "Clips" }), el("ul", {}, ...used.map((h) =>
    el("li", { title: recipeText(h.recipe) }, el("button", { className: "link", onclick: () => { ed.work(); ed.pick([h]); timeline.reveal(ed.first + secs(h.range)[0]); } }, el("b", { textContent: `${barBeat(h.range[0])} – ${barBeat(h.range[1])}` }), ` ${h.name}${h.recipe && h.name === "Inpainted" ? ` · seed ${h.recipe.seed}` : ""}`))))] : []));
}

function swapTake(take, next) {
  ed.takes = ed.takes.flatMap((t) => t !== take ? [t] : next ? [next] : []);
  if (ed.src.take === take) ed.src = next ? { kind: "take", take: next } : WORK;
  if (ed.other?.take === take) ed.other = next ? { kind: "take", take: next } : null;
  refresh();
}

function renderPassage() {
  const host = $("ed-passage"), { src } = ed, banner = $("ed-banner");
  banner.hidden = src === WORK;
  if (src !== WORK) banner.textContent = src.kind === "take" ? `Listening to ${src.take.name}` : "Listening to a candidate inside your chart";
  if (!ed.range) return host.replaceChildren(el("h3", { textContent: "Passage" }), el("p", { className: "hint", textContent: "Scrub on the ruler. Mark In / Out with I and O, or drag across the waveform or a take. Drag either edge to trim." }));
  const [a, b] = ed.range, whole = Number.isInteger(+(a).toFixed(3)) && Number.isInteger(+(b).toFixed(3));
  const parts = [el("h3", { textContent: "Passage" }), el("p", { className: "span" }, el("b", { textContent: `${barBeat(a)} – ${barBeat(b)}` }), ` ${plural(+(b - a).toFixed(3), "beat")}`)];
  if (src.kind !== "candidate") {
    parts.push(el("button", { textContent: "Clear In / Out (Esc)", onclick: clearMarks }));
    if (!whole) parts.push(el("button", { textContent: "Round to whole beats", onclick: () => ed.setRange(Math.floor(a + 1e-6), Math.ceil(b - 1e-6)) }));
  }
  if (src.kind === "take") parts.push(el("button", { className: "primary", textContent: "Overwrite in place (Enter)", onclick: () => ed.use() }),
    el("p", { className: "hint", textContent: "Drag the marked take onto My chart to overwrite elsewhere. Hold Shift to lock timing. Red means a hold or slide crosses an edge." }));
  if (src.kind === "candidate") {
    parts.push(el("p", { className: "recipe", textContent: recipeText(src.recipe) }), el("p", { className: "hint", textContent: src.notes.length ? `${plural(src.notes.length, "note")}, heard with ${LEAD} beats on each side.` : "The model left this passage empty." }),
      el("div", { className: "open" }, el("button", { className: "primary", textContent: "Accept", onclick: () => accept(src) }), el("button", { textContent: "Discard", onclick: () => discard(src) })));
  }
  const own = models.filter((m) => m.inpaint), songs = models.filter((m) => !m.inpaint), blends = [REF_B, REF_C].every((p) => songs.some((m) => m.path === p)) ? BLENDS : [];
  const list = [...own.map((m) => [m.path, `${m.name} · experimental`]), ...songs.map((m) => [m.path, m.name]), ...blends.map((b) => [`${REF_B}@${b},${REF_C}@${100 - b}`, `Blend · B ${b} / C ${100 - b}`])];
  const problem = list.length ? fillProblem() : null, box = [el("h3", { textContent: "Rewrite with a model" })];
  if (!list.length) box.push(el("p", { className: "hint", textContent: "This needs a model. Everything else here works without one." }),
    el("button", { textContent: "Get a model", disabled: running, onclick: guard(() => getModels(downloads.filter((d) => d.inpaint).map((d) => d.path))) }));
  else {
    if (!list.some(([path]) => path === ed.inpaintModel)) ed.inpaintModel = list[0][0];
    const pick = choice(list, ed.inpaintModel);
    pick.title = ed.inpaintModel;
    pick.onchange = () => { ed.inpaintModel = pick.value; renderPassage(); };
    const touch = el("input", { type: "checkbox", checked: ed.fillTouch, onchange: () => { ed.fillTouch = touch.checked; } });
    const mine = ed.candidates.some((c) => c.slot === ed.slot && c.a === a && c.b === b);
    box.push(el("p", { className: "hint", textContent: own.some((m) => m.path === ed.inpaintModel) ? "Writes new notes from the music and your notes on both sides. You hear it before anything changes."
      : "Continues from your notes before the passage, four times, and keeps the version that leads best into the notes after it. You hear it before anything changes." }), field("Model", pick),
      el("label", { className: "switch" }, touch, el("i"), el("span", { textContent: "Touch notes" })),
      el("button", { textContent: mine ? "Try another seed" : "Write a new passage", disabled: !!problem || running, onclick: inpaint }));
    if (problem) box.push(el("p", { className: "warn", textContent: problem }));
    if (crossing(ed.chart.notes, ...secs(ed.range)).length) box.push(el("button", { textContent: "Grow the passage to fit", onclick: () => ed.setRange(...grow(ed.chart.notes).map((x, i) => i ? Math.ceil(x - 1e-3) : Math.floor(x + 1e-3))) }));
  }
  host.replaceChildren(...parts, ...box);
}

// "1/3", "0.5" or "2"
function number(text) {
  const [a, b] = text.split("/").map(Number), v = b === undefined ? a : a / b;
  return text.trim() && Number.isFinite(v) ? v : null;
}

function renderInspector() {
  const host = $("ed-inspector"), sel = [...ed.sel], focus = document.activeElement?.dataset?.key;
  if (!sel.length && ed.picked.length) return host.replaceChildren(el("h3", { textContent: ed.picked.length > 1 ? plural(ed.picked.length, "clip") : ed.picked[0].name }),
    el("p", { className: "hint", textContent: "Drag to move, or drag an edge to trim. Alt+←/→ moves by one snap step, Shift+click picks several. Deleting brings back what is underneath. A ripple also moves everything after it: Ctrl+drag an edge, or Shift+Delete." }),
    el("div", { className: "open" }, el("button", { textContent: "Copy", onclick: copy }), el("button", { textContent: "Delete", onclick: removeSelected }), el("button", { textContent: "Ripple delete", onclick: ed.rippleDelete })));
  if (!sel.length) return host.replaceChildren(el("h3", { textContent: "Notes" }), el("p", { className: "hint", textContent: "Pick a tool, then click the ring or a lane. Or press 1–8 to add notes at the cursor, even while the song plays. Press the number again to take a note away." }));
  const key = (k, e) => { e.dataset.key = k; return e; };
  const num = (k, label, value, apply, min = 0) => {
    const i = key(k, input(+value.toFixed(4)));
    i.onchange = () => { const v = number(i.value); if (v === null || v < min) { toast("Enter beats, like 1, 0.5 or 1/3."); return renderInspector(); } if (writable()) apply(v); };
    return field(label, i);
  };
  const beats = (from, len) => secToBeat(ed.bpms, from + len) - secToBeat(ed.bpms, from), length = (from, b) => beatToSec(ed.bpms, secToBeat(ed.bpms, from) + b) - from;
  const toggle = (label, k, ok) => { const some = sel.filter(ok); return some.length ? [Object.assign(key(k, el("button", { textContent: label, onclick: () => flag(k, ok) })), { ariaPressed: String(some.every((n) => n[k])) })] : []; };
  const parts = [el("h3", { textContent: sel.length > 1 ? plural(sel.length, "note") : { tap: "Tap", hold: "Hold", slide: "Slide", touch: "Touch", touch_hold: "Touch hold" }[sel[0].kind] })];
  parts.push(el("div", { className: "flags" }, ...toggle("Break", "brk", (n) => isButton(n) || n.brk), ...toggle("EX", "ex", (n) => isButton(n) || n.ex), ...toggle("Firework", "firework", (n) => !isButton(n) || n.firework)));

  if (sel.length === 1) {
    const [n] = sel, put = (m) => ed.replace([n], [m]);
    const pos = key("pos", choice((isButton(n) ? BUTTONS : SENSORS).map((p) => [p, p]), n.pos));
    pos.onchange = () => { if (writable()) put(isButton(n) ? rotate(n, +pos.value - +n.pos) : { ...n, pos: pos.value }); };
    const kinds = isButton(n) ? [["tap", "Tap"], ["hold", "Hold"], ["slide", "Slide"]] : [["touch", "Touch"], ["touch_hold", "Touch hold"]], kind = key("kind", choice(kinds, n.kind));
    kind.onchange = () => {
      if (!writable()) return;
      const tool = ed.tool;
      ed.tool = kind.value;
      put({ ...n, kind: kind.value, star: "", nostar: "", dur: newNote(n.pos, n.beat).dur, slides: newNote(n.pos, n.beat).slides });
      ed.tool = tool;
    };
    parts.push(el("div", { className: "pair" }, field("Position", pos), field("Type", kind)), num("beat", "Beat, from 0", n.beat, (v) => put(retime(n, ed.bpms, v))));
    if (n.dur) parts.push(num("dur", "Length in beats", beats(n.t, n.dur), (v) => put({ ...n, dur: length(n.t, v) }), 1e-3));
    n.slides.forEach((s, i) => {
      const slide = (patch) => put({ ...n, slides: n.slides.map((x, j) => j === i ? { ...x, ...patch } : x) });
      const setSegments = (segments) => slide({ segments: segments.map((g) => ({ ...g, dur: null })) });
      let at = +n.pos;
      const rows = s.segments.map((g, j) => {
        const start = at;
        at = g.end;
        const shape = key(`s${i}.${j}`, choice(SHAPES.map(([label], x) => [x, label]), SHAPES.findIndex((x) => x[1] === g.shape && x[2] === (g.dir ?? "")))), ends = legalEnds(g.shape, start);
        const end = key(`e${i}.${j}`, choice([...new Set([...ends, g.end])].sort().map((e) => [e, `to ${e}`]), g.end));
        // later segments start where this one ends, so an end that became impossible moves to the opposite button
        const redo = (seg) => { let from = seg.end; setSegments([...s.segments.slice(0, j), seg, ...s.segments.slice(j + 1).map((x) => { const y = legalEnds(x.shape, from).includes(x.end) ? x : makeSegment(x.shape, x.dir, from, x.end); from = y.end; return y; })]); };
        shape.onchange = () => { if (writable()) redo(makeSegment(SHAPES[shape.value][1], SHAPES[shape.value][2], start, g.end)); };
        end.onchange = () => { if (writable()) redo({ ...makeSegment(g.shape, g.dir, start, +end.value) }); };
        const row = [shape, end];
        if (g.shape === "edgefold" && legalMids(start, g.end).length > 1) { const mid = choice(legalMids(start, g.end).map((m) => [m, `via ${m}`]), g.mid); mid.onchange = () => { if (writable()) redo({ ...g, mid: +mid.value }); }; row.push(mid); }
        if (s.segments.length > 1 && j === s.segments.length - 1) row.push(el("button", { className: "mini", textContent: "×", title: "Remove this part", onclick: () => writable() && setSegments(s.segments.slice(0, -1)) }));
        return el("div", { className: "leg" }, ...row);
      });
      parts.push(el("fieldset", { className: "path" }, el("legend", { textContent: n.slides.length > 1 ? `Path ${i + 1}` : "Path" }), ...rows,
        el("div", { className: "pair" }, num(`w${i}`, "Wait, in beats", beats(n.t, s.delay), (v) => slide({ delay: length(n.t, v) })),
          num(`d${i}`, "Slide, in beats", beats(n.t + s.delay, s.dur), (v) => { const dur = length(n.t + s.delay, v); slide({ dur, segments: s.segments.map((g) => g.dur == null ? g : { ...g, dur: g.dur * dur / s.dur }) }); }, 1e-3)),
        el("div", { className: "flags" }, el("button", { textContent: "Break slide", ariaPressed: String(s.brk), onclick: () => writable() && slide({ brk: !s.brk }) }),
          el("button", { textContent: "Extend path", onclick: () => writable() && setSegments([...s.segments, makeSegment("straight", "", at, turn(at, 4))]) }),
          ...(n.slides.length > 1 ? [el("button", { textContent: "Remove path", onclick: () => writable() && put({ ...n, slides: n.slides.filter((_, j) => j !== i) }) })] : []))));
    });
    if (n.slides.length) parts.push(el("button", { textContent: "Add another path", onclick: () => { const s = n.slides[0]; if (writable()) put({ ...n, slides: [...n.slides, { ...s, brk: false, segments: [makeSegment("straight", "", +n.pos, turn(+n.pos, 3))] }] }); } }));
  } else parts.push(el("p", { className: "hint", textContent: "Alt+←/→ moves them by one snap step, Alt+↑/↓ turns them around the ring." }));
  parts.push(el("div", { className: "open" }, el("button", { textContent: "Copy", onclick: copy }), el("button", { textContent: "Delete", onclick: removeSelected })));
  host.replaceChildren(...parts);
  if (focus) host.querySelector(`[data-key="${focus}"]`)?.focus();
}

function setTool(tool) {
  ed.tool = tool;
  ed.pending = null;
  edRing.targets = tool.startsWith("touch") ? SENSORS : BUTTONS;
  renderTools();
}

function renderTools() {
  const buttons = TOOLS.map(([id, name, k]) => { const b = el("button", { title: `${name} (${k})`, onclick: () => setTool(id) }, name, el("kbd", { textContent: k })); b.setAttribute("aria-pressed", ed.tool === id); return b; });
  const extra = [];
  if (ed.tool === "slide") { const s = choice(SHAPES.map(([label], i) => [i, label]), SHAPES.indexOf(ed.shape)); s.ariaLabel = "Slide shape"; s.onchange = () => { ed.shape = SHAPES[s.value]; ed.pending = null; renderTools(); }; extra.push(s); }
  if (ed.tool.startsWith("touch")) { const s = choice([..."ABDE"].map((g) => [g, `Keys 1–8: ${g}`]), ed.group); s.onchange = () => { ed.group = s.value; }; extra.push(s); }
  if (["hold", "slide", "touch_hold"].includes(ed.tool)) { const s = choice([[0.25, "¼ beat"], [0.5, "½ beat"], [1, "1 beat"], [2, "2 beats"], [4, "4 beats"]], ed.length_); s.ariaLabel = "Length of new notes"; s.onchange = () => { ed.length_ = +s.value; }; extra.push(s); }
  if (ed.pending) extra.push(el("span", { className: "hint", textContent: `From ${ed.pending} to…` }));
  $("ed-tools").replaceChildren(...buttons, ...extra);
}

const details = guard(async () => {
  const s = ed.state, c = ed.chart, one = c.bpms.length === 1;
  const title = input(s.title), artist = input(s.artist), des = input(c.des), level = levels(c.level), first = input(s.first, { type: "number", step: "any" });
  const bpm = input(one ? c.bpms[0][2] : `${c.bpms.length} tempos`, { disabled: !one });
  if (!await ask("Chart details", [el("div", { className: "pair" }, field("Title", title), field("Artist", artist)), el("div", { className: "pair" }, field(`${slotName(ed.slot)} level`, level), field("Charter", des)),
    el("div", { className: "pair" }, field("First beat, in seconds", first), field(`BPM of ${slotName(ed.slot)}`, bpm)),
    el("p", { className: "hint", textContent: "The first beat applies to every difficulty. Changing the BPM keeps notes on their beats." })], [["Cancel", false], ["Apply", true, true]])) return;
  const tempo = one ? +bpm.value : c.bpms[0][2], start = +first.value;
  if (!(tempo > 0) || first.value === "" || !Number.isFinite(start)) return toast("Enter a BPM above 0 and a first beat in seconds.");
  const patch = { level: level.value, des: des.value };
  if (one && tempo !== c.bpms[0][2]) { patch.bpms = [[0, 0, tempo]]; const move = (notes) => notes.map((n) => retime(n, patch.bpms, n.beat, c.bpms)); patch.base = move(c.base); patch.clips = c.clips.map((k) => ({ ...k, notes: move(k.notes) })); patch.end = null; }
  commit({ title: title.value.trim() || s.title, artist: artist.value.trim(), first: start }, patch);
});

// ---------- blank chart
const blankChart = guard(async () => {
  if (running) throw "Wait for the current job to finish, or cancel it.";
  let path = song, found = null;
  const name = el("b"), title = input($("title").value), artist = input($("artist").value), slot = choice(SLOTS.map(([, n], i) => [String(i + 1), n]), "5"), level = levels("13");
  const bpm = input("", { type: "number", min: 20, max: 999, step: "any" }), first = input(0, { type: "number", step: "any" });
  const show = () => { name.textContent = path ? path.split(/[\\/]/).pop() : "No song chosen"; if (path && !title.value) title.value = name.textContent.replace(/\.\w+$/, ""); };
  const choose = el("button", { type: "button", textContent: "Choose a song", onclick: guard(async () => { path = await dialog.open({ filters: [{ name: "Audio", extensions: AUDIO }] }) ?? path; show(); }) });
  const detect = el("button", { type: "button", textContent: "Detect", onclick: guard(async () => {
    if (!path) return toast("Choose a song first.");
    detect.disabled = true; detect.textContent = "Listening…";
    try { found = await bridge("tempo", { audio: path }); bpm.value = +found.bpms[0][2].toFixed(3); first.value = +found.first.toFixed(4); if (found.bpms.length > 1) toast(`Found ${found.bpms.length} tempo sections; all of them are used unless you change the BPM.`); }
    finally { detect.disabled = false; detect.textContent = "Detect"; }
  }) });
  bpm.oninput = () => { found = null; };
  show();
  for (;;) {
    if (!await ask("New blank chart", [el("div", { className: "chosen" }, name, choose), el("div", { className: "pair" }, field("Title", title), field("Artist", artist)),
      el("div", { className: "pair" }, field("Difficulty", slot), field("Level", level)), el("div", { className: "pair" }, field("BPM", el("span", { className: "joined" }, bpm, detect)), field("First beat, in seconds", first))],
      [["Cancel", false], ["Start writing", true, true]])) return;
    if (path && +bpm.value > 0 && first.value !== "") break;
    toast(path ? "Enter the BPM, or let the app detect it." : "Choose a song first.");
  }
  toast("Preparing the song…");
  enter(await bridge("blank", { audio: path, title: title.value.trim() || "Untitled", artist: artist.value.trim(), bpms: found?.bpms ?? [[0, 0, +bpm.value]], first: +first.value, slot: +slot.value, level: level.value }));
  setTool("tap");
});

// ---------- wiring
$("ed-snap").append(...[4, 8, 12, 16, 24, 32, 48, 64, 96].map((n) => el("option", { value: n, textContent: `1/${n}` })));
$("ed-snap").value = 16;
$("ed-back").onclick = guard(leave);
$("ed-details").onclick = details;
$("ed-undo").onclick = undo;
$("ed-redo").onclick = redo;
$("ed-save").onclick = save;
$("ed-export").onclick = exportChart;
$("ed-take-adx").onclick = guard(async () => importTakes(await dialog.open({ multiple: true, filters: [{ name: "AstroDX chart", extensions: ["adx", "zip"] }] })));
$("ed-take-folder").onclick = guard(async () => importTakes(await dialog.open({ directory: true })));
$("ed-take-new").onclick = generateTracks;
$("ed-models").onclick = $("get-models").onclick = guard(() => getModels());
$("ed-cancel").onclick = () => invoke("cancel");
$("ed-play").onclick = playEditor;
$("ed-zoom").oninput = () => ed.setZoom(+$("ed-zoom").value);
$("ed-rate").onchange = () => { audio.playbackRate = +$("ed-rate").value; };
$("ed-volume").oninput = () => { audio.volume = +$("ed-volume").value; };
$("edit").onclick = () => openInEditor(`out/${folder}`, chart.slot);
for (const b of document.querySelectorAll("[data-open]")) b.onclick = guard(async () => {
  if (!canEdit) return toast("Finish the setup step first.");
  if (b.dataset.open === "blank") return blankChart();
  const path = await dialog.open(b.dataset.open === "folder" ? { directory: true } : { filters: [{ name: "AstroDX chart", extensions: ["adx", "zip"] }] });
  if (path) await openInEditor(path);
});
for (const type of ["play", "pause"]) audio.addEventListener(type, () => { $("ed-play").classList.toggle("playing", !audio.paused); $("ed-play").setAttribute("aria-label", audio.paused ? "Play" : "Pause"); });

function ringPos(e) {
  const r = $("ed-ring").getBoundingClientRect(), x = (e.clientX - r.left - r.width / 2) / edRing.R, y = -(e.clientY - r.top - r.height / 2) / edRing.R;
  const far = (p) => { const [a, b] = xy(p); return Math.hypot(a - x, b - y); }, best = edRing.targets.reduce((p, q) => far(q) < far(p) ? q : p);
  return far(best) < (ed.tool.startsWith("touch") ? 0.2 : 0.34) ? best : null;
}
$("ed-ring").onpointerdown = (e) => {
  const pos = ringPos(e);
  if (!pos || e.button) return;
  if (["select", "razor"].includes(ed.tool)) {
    const n = ed.notes.filter((n) => n.pos === pos).sort((a, b) => Math.abs(a.t - ed.cursor) - Math.abs(b.t - ed.cursor))[0];
    return ed.select(n && Math.abs(n.t - ed.cursor) < 0.5 ? [n] : []);
  }
  enterButton(pos);
};
$("ed-ring").onpointerup = (e) => { const pos = ringPos(e); if (ed.pending && pos && pos !== ed.pending) enterButton(pos); };

function cycle(by) {
  const all = [WORK, ...ed.tracks.map((t) => t.src)], at = all.findIndex(isHeard) + by;
  if (!all[at]) return;
  listenTo(all[at]);
  $("ed-sources").children[at - 1]?.scrollIntoView({ block: "nearest" });
}

function markAtCursor(out) {
  const beat = snap(secToBeat(ed.bpms, ed.cursor)), [a, b] = ed.range ?? [0, 0];
  if (out) ed.setRange(a < beat ? a : 0, beat);
  else ed.setRange(beat, b);
}

function clearMarks() {
  ed.anchor = null;
  ed.sel.clear();
  ed.setRange(null);
}

const KEYS = {
  Space: playEditor, KeyQ: () => setTool("select"), KeyW: () => setTool("tap"), KeyE: () => setTool("hold"), KeyR: () => setTool("slide"), KeyT: () => setTool("touch"), KeyY: () => setTool("touch_hold"), KeyC: () => setTool("razor"),
  KeyB: () => flag("brk", isButton), KeyX: () => flag("ex", isButton), KeyF: () => flag("firework", (n) => !isButton(n)),
  KeyL: () => $("ed-loop").click(), KeyV: () => listenTo(ed.src === WORK ? ed.other ?? WORK : WORK), Delete: removeSelected, Backspace: removeSelected,
  ArrowUp: () => cycle(-1), ArrowDown: () => cycle(1),
  KeyI: () => markAtCursor(false), KeyO: () => markAtCursor(true),
  Equal: () => ed.setZoom(Math.log2(timeline.zoom) + 0.5), Minus: () => ed.setZoom(Math.log2(timeline.zoom) - 0.5),
  Escape: () => { if (tracks.drag) tracks.end(); else if (timeline.drag) timeline.cancel(); else if (ed.pending) { ed.pending = null; renderTools(); } else clearMarks(); },
  Home: () => { ed.seek(ed.first); timeline.reveal(ed.first); }, End: () => { ed.seek(ed.length); timeline.reveal(ed.length); },
  BracketLeft: () => { $("ed-snap").selectedIndex = Math.max(0, $("ed-snap").selectedIndex - 1); }, BracketRight: () => { $("ed-snap").selectedIndex = Math.min(8, $("ed-snap").selectedIndex + 1); },
};
const CTRL = { KeyZ: (e) => e.shiftKey ? redo() : undo(), KeyY: redo, KeyS: save, KeyC: copy, KeyV: paste, KeyX: () => { copy(); removeSelected(); }, KeyK: () => ed.razor(secToBeat(ed.bpms, ed.cursor)), KeyA: () => ed.select(ed.notes) };

addEventListener("keydown", (e) => {
  if (!editing() || $("dialog").open) return;
  if ((tracks.drag || timeline.drag) && e.code !== "Escape") return;
  const typing = e.target.closest("input:not([type=checkbox], [type=range]), select");
  if (typing && !(e.ctrlKey && e.code === "KeyS")) { if (e.key === "Escape") e.target.blur(); return; }
  const arrow = { ArrowLeft: -1, ArrowRight: 1 }[e.code], digit = /^(Digit|Numpad)([0-8])$/.exec(e.code)?.[2];
  let run;
  if (e.ctrlKey) run = CTRL[e.code] && (() => CTRL[e.code](e));
  else if (e.altKey) run = arrow ? () => nudge(arrow * ed.step) : { ArrowUp: () => writable() && change((n) => rotate(n, -1)), ArrowDown: () => writable() && change((n) => rotate(n, 1)) }[e.code];
  else if (arrow) run = () => step(arrow, e.shiftKey);
  else if (digit) run = () => { const touch = ed.tool.startsWith("touch"); if (!e.repeat && (touch || digit !== "0")) enterButton(!touch ? digit : digit === "0" ? "C" : ed.group + digit); };
  else if (e.shiftKey && ["Delete", "Backspace"].includes(e.code)) run = ed.rippleDelete;
  else run = KEYS[e.code];
  if (e.code === "Enter" && !e.repeat && !e.target.closest("button, summary")) run = ed.use;
  if (run) { e.preventDefault(); run(); }
});

appWindow.getCurrentWindow().onCloseRequested(async (e) => { if (editing() && !await mayLeave()) e.preventDefault(); });

frame();
setup();
