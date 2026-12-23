// node --test gui/test/chart.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const c = require("../ui/chart.js");

const FLAT = [[0, 0, 120]];
const CHANGE = [[0, 0, 120], [2, 4, 240]];   // 0.5 s per beat, then 0.25 s from beat 4
const note = (beat, pos = "1", more = {}, bpms = FLAT) => ({ pos, kind: "tap", dur: null, slides: [], broken: false, beat, t: c.beatToSec(bpms, beat), ...more });
const slide = (beat, delay, dur) => note(beat, "1", { kind: "slide", slides: [{ delay, dur, brk: false, segments: [{ shape: "straight", end: 5, dir: "", mid: 0, dur: null }] }] });

test("tempo map converts both ways across a change", () => {
  assert.equal(c.beatToSec(CHANGE, 6), 2.5);
  assert.equal(c.secToBeat(CHANGE, 2.5), 6);
});

test("moving across a tempo change keeps lengths in beats", () => {
  const moved = c.retime(note(0, "1", { kind: "hold", dur: 1 }), CHANGE, 4);
  assert.deepEqual([moved.t, moved.dur], [2, 0.5]);
});

test("moving at one tempo leaves lengths bit-identical", () => {
  assert.equal(c.retime(note(0, "1", { dur: 0.1234567 }), FLAT, 3.3).dur, 0.1234567);
});

test("splice replaces only the passage and keeps the very same outside notes", () => {
  const work = [0, 1, 2, 3, 4].map((b) => note(b)), take = [1, 1.5, 2, 3].map((b) => note(b, "7"));
  const out = c.splice(work, take, 0.5, 1.5);   // beats 1 to 3, end excluded
  assert.deepEqual(out.map((n) => [n.beat, n.pos]), [[0, "1"], [1, "7"], [1.5, "7"], [2, "7"], [3, "1"], [4, "1"]]);
  assert.ok(out[0] === work[0] && out[4] === work[3]);
});

test("a hold or slide over an edge is found, and expanding includes whole actions", () => {
  const hold = note(0, "1", { kind: "hold", dur: 1 }), s = slide(3, 0.5, 1);   // ends at 3 s
  const next = note(5, "2", { kind: "hold", dur: 1 });                          // 2.5 s to 3.5 s
  assert.equal(c.crossing([hold], 0.5, 2).length, 1);
  assert.equal(c.crossing([hold], 1, 2).length, 0);     // ending exactly on the edge is fine
  assert.deepEqual(c.expand([[hold, s], [next]], 0.5, 2), [0, 3.5]);
});

test("a take with another offset keeps its place in the audio", () => {
  const take = { bpms: FLAT, notes: [note(2)] };
  assert.equal(c.align(take, 1, FLAT, 1).exact, true);
  const r = c.align(take, 1.25, FLAT, 1);
  assert.deepEqual([r.exact, r.notes[0].t, r.notes[0].beat], [false, 1.25, 2.5]);
});

test("an added note joins the chord at that instant, and replaces a note in the same place", () => {
  const work = [note(1, "1", { t: 0.5004 }), note(2)];
  const r = c.addNotes(work, [note(1, "5"), note(2, "1", { brk: true })]);
  assert.deepEqual([r.added[0].t, r.replaced, r.notes.length], [0.5004, 1, 3]);
  assert.equal(c.toGroups(r.notes, FLAT)[0].notes.length, 2);
});

test("rotation turns slide ends with the note", () => {
  const r = c.rotate(slide(0, 0.5, 1), -1);
  assert.deepEqual([r.pos, r.slides[0].segments[0].end], ["8", 4]);
  assert.equal(c.rotate(note(0, "E8"), 1).pos, "E1");
});

test("inpainting limits are explained", () => {
  const ok = { a: 4, b: 8, notes: [], bpms: FLAT, first: 0, audioLength: 60, slot: 5, level: "13", levels: ["13"] };
  assert.equal(c.inpaintProblem(ok), null);
  assert.match(c.inpaintProblem({ ...ok, a: 4.5 }), /whole beats/);
  assert.match(c.inpaintProblem({ ...ok, b: 21 }), /1–16/);
  assert.match(c.inpaintProblem({ ...ok, audioLength: 3 }), /past the end/);
  assert.match(c.inpaintProblem({ ...ok, notes: [slide(3, 0.5, 1)] }), /crosses/);
});

test("every legal slide has a finite path that ends on its button", () => {
  for (const shape of Object.keys(c.REL_END)) for (const dir of ["cw", "ccw", "s", "z"]) for (const end of c.legalEnds(shape, 3)) {
    const n = { pos: "3" }, path = c.slidePath(n, { segments: [c.makeSegment(shape, dir, 3, end)] });
    assert.ok(path.flat().every(Number.isFinite), shape);
    const [x, y] = c.xy(String(end));
    assert.ok(Math.hypot(path.at(-1)[0] - x, path.at(-1)[1] - y) < 1e-6, `${shape} ${end}`);
  }
});
