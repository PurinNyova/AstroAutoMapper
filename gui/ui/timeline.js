// The beat timeline: ruler, waveform, eight button lanes and a touch lane. It draws and reports gestures; the editor
// decides what they mean. Times are seconds in the audio; beats are the working chart's.
const RULER = 24, WAVE = 44, LANES = 9;
const TRACK = 44;   // height of a row in Tracks; style.css uses the same

// Sizes a canvas to its box and clears it. Returns its context, or null while it is hidden.
function sheet(canvas) {
  const w = canvas.clientWidth, h = canvas.clientHeight, ratio = devicePixelRatio, g = canvas.getContext("2d");
  if (!w || !h) return null;
  if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) { canvas.width = Math.round(w * ratio); canvas.height = Math.round(h * ratio); }
  g.setTransform(ratio, 0, 0, ratio, 0, 0);
  g.fillStyle = "#0b0d15"; g.fillRect(0, 0, w, h);
  return g;
}

class Timeline {
  // host: { notes, sel, bpms, first, step, cursor, range, loop, readonly, tool, accent, ... } read on every draw
  constructor(canvas, host) {
    this.canvas = canvas;
    this.g = canvas.getContext("2d");
    this.host = host;
    this.left = 0;
    this.zoom = 96;        // pixels per second
    this.peaks = null;
    this.drag = null;
    this.preview = null;   // { hide: Set, show: [] } while dragging notes
    canvas.addEventListener("pointerdown", (e) => this.down(e));
    canvas.addEventListener("pointermove", (e) => this.move(e));
    canvas.addEventListener("pointerup", (e) => this.up(e));
    canvas.addEventListener("pointercancel", () => { this.drag = this.preview = null; });
    canvas.addEventListener("contextmenu", (e) => { e.preventDefault(); const n = this.hit(...this.at(e))?.note; if (n) host.remove(n); });
    canvas.addEventListener("wheel", (e) => this.wheel(e), { passive: false });
  }

  wheel(e) {
    e.preventDefault();
    if (e.ctrlKey) this.host.setZoom(Math.log2(this.zoom) - e.deltaY / 400, this.time(this.at(e)[0]));
    else this.scroll(this.left + (e.deltaY + e.deltaX) / this.zoom);
  }

  get w() { return this.canvas.clientWidth; }
  get h() { return this.canvas.clientHeight; }
  get lane() { return (this.h - RULER - WAVE) / LANES; }
  x(t) { return (t - this.left) * this.zoom; }
  time(x) { return this.left + x / this.zoom; }
  noteX(n) { return this.x(this.host.first + n.t); }
  laneOf(pos) { return isButton({ pos }) ? +pos - 1 : 8; }
  y(pos) { return RULER + WAVE + (this.laneOf(pos) + 0.5) * this.lane; }
  at(e) { const r = this.canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; }
  beat(x) { return secToBeat(this.host.bpms, this.time(x) - this.host.first); }
  scroll(left) { this.left = Math.max(-0.5, Math.min(left, Math.max(0, this.host.length - 1))); }

  setZoom(zoom, anchor) {
    const x = this.x(anchor);
    this.zoom = zoom;
    this.scroll(anchor - x / zoom);
  }

  reveal(t, playing) {
    const x = this.x(t);
    if (playing ? x > this.w * 0.8 || x < 0 : x > this.w - 30 || x < 30) this.scroll(t - this.w * (playing ? 0.15 : 0.4) / this.zoom);
  }

  async loadWave(url) {
    this.peaks = null;
    const data = await (await fetch(url)).arrayBuffer();
    const buffer = await new OfflineAudioContext(1, 1, 22050).decodeAudioData(data);
    const pcm = buffer.getChannelData(0), size = Math.round(buffer.sampleRate / 200), peaks = new Float32Array(Math.ceil(pcm.length / size));
    for (let i = 0; i < pcm.length; i++) { const v = Math.abs(pcm[i]), k = (i / size) | 0; if (v > peaks[k]) peaks[k] = v; }
    this.peaks = peaks;   // one per 5 ms
  }

  hit(x, y) {
    if (y < RULER + WAVE) return null;
    const lane = Math.floor((y - RULER - WAVE) / this.lane);
    for (const n of [...this.host.notes].reverse()) {
      if (this.laneOf(n.pos) !== lane) continue;
      const a = this.noteX(n), b = n.dur ? a + n.dur * this.zoom : a;
      if (n.dur && Math.abs(x - b) < 6 && b - a > 10) return { note: n, tail: true };
      if (x > a - 9 && x < b + 9) return { note: n };
    }
    return null;
  }

  down(e) {
    if (e.button) return;
    this.canvas.setPointerCapture(e.pointerId);
    this.canvas.focus();
    const { host } = this, [x, y] = this.at(e), beat = this.beat(x), hit = this.hit(x, y);
    if (y < RULER + WAVE) this.drag = { kind: "range", x, from: beat };
    else if (hit) {
      if (e.ctrlKey || e.shiftKey) { host.toggle(hit.note); return; }
      if (!host.sel.has(hit.note)) host.select([hit.note]);
      this.drag = { kind: hit.tail ? "tail" : "notes", x, y, note: hit.note };
    } else if (host.tool === "select" || e.shiftKey) this.drag = { kind: "box", x, y, keep: e.ctrlKey || e.shiftKey ? [...host.sel] : [] };
    else this.drag = { kind: "draw", x, y, from: beat, pos: String(Math.min(9, Math.floor((y - RULER - WAVE) / this.lane) + 1)) };
  }

  move(e) {
    const { host, drag } = this, [x, y] = this.at(e);
    if (!drag) {
      const hit = this.hit(x, y);
      this.canvas.style.cursor = hit ? (hit.tail ? "ew-resize" : "grab") : y < RULER + WAVE ? "text" : host.tool === "select" ? "default" : "crosshair";
      return;
    }
    if (!drag.moved && Math.hypot(x - drag.x, y - (drag.y ?? y)) < 4) return;
    drag.moved = true;
    if (drag.kind === "range") host.setRange(...[drag.from, this.beat(x)].sort((a, b) => a - b), true);
    if (drag.kind === "box") {
      drag.to = [x, y];
      const [x1, x2] = [drag.x, x].sort((a, b) => a - b), [y1, y2] = [drag.y, y].sort((a, b) => a - b);
      host.select([...drag.keep, ...host.notes.filter((n) => { const nx = this.noteX(n), ny = this.y(n.pos); return nx >= x1 && nx <= x2 && ny >= y1 && ny <= y2; })]);
    }
    if (drag.kind === "notes") {
      const lanes = Math.round((y - drag.y) / this.lane);
      this.preview = { hide: host.sel, show: drag.result = host.shifted((x - drag.x) / this.zoom, isButton(drag.note) ? lanes : 0, drag.note) };
    }
    if (drag.kind === "tail" || drag.kind === "draw") {
      const show = drag.kind === "tail" ? host.resized(drag.note, this.beat(x)) : host.drawn(drag.pos, drag.from, this.beat(x));
      this.preview = { hide: new Set([drag.note]), show: drag.result = show ? [show] : [] };
    }
  }

  up(e) {
    const { host, drag } = this, [x] = this.at(e);
    this.drag = this.preview = null;
    if (!drag) return;
    if (!drag.moved) {
      if (drag.kind === "range") { host.setRange(null); host.seek(this.time(x)); }
      if (drag.kind === "box") { host.select(drag.keep); host.seek(this.time(x)); }
      if (drag.kind === "draw") host.add([host.drawn(drag.pos, drag.from, drag.from)].filter(Boolean));
      return;
    }
    if (drag.kind === "notes") host.replace([...host.sel], drag.result, "Move");
    if (drag.kind === "tail") host.replace([drag.note], drag.result, "Resize");
    if (drag.kind === "draw") host.add(drag.result);
  }

  draw() {
    const { canvas, g, host, w, h } = this;
    if (!sheet(canvas)) return;
    const top = RULER + WAVE, lane = this.lane;
    for (let i = 0; i < LANES; i += 2) { g.fillStyle = "#10131e"; g.fillRect(0, top + i * lane, w, lane); }
    for (const { range, color } of host.clips) {   // where each spliced passage came from; later ones cover earlier ones
      const [a, b] = this.span(range);
      g.fillStyle = "#0b0d15"; g.fillRect(a, RULER, b - a, WAVE);
      g.globalAlpha = 0.3; g.fillStyle = color; g.fillRect(a, RULER, b - a, WAVE);
      g.globalAlpha = 1; g.fillRect(a, top - 3, b - a - 1, 3);
    }
    this.shade(g, h);
    this.grid(top);
    if (this.peaks) {
      g.fillStyle = "#5a648c";
      const mid = RULER + WAVE / 2;
      for (let x = 0; x < w; x++) {
        const a = Math.floor(this.time(x) * 200), b = Math.max(a + 1, Math.floor(this.time(x + 1) * 200));
        let p = 0;
        for (let i = Math.max(0, a); i < b && i < this.peaks.length; i++) p = Math.max(p, this.peaks[i]);
        const tall = Math.max(0.5, p * (WAVE / 2 - 3));
        g.fillRect(x, mid - tall, 1, tall * 2);
      }
    }
    g.fillStyle = "#6b7294"; g.font = "600 11px Bahnschrift, sans-serif"; g.textBaseline = "middle";

    const hide = this.preview?.hide, seen = (n) => this.noteX(n) < w + 20 && this.x(host.first + endOf(n)) > -20;
    for (const n of host.notes) if (seen(n) && !hide?.has(n)) this.note(n, host.sel.has(n));
    for (const n of this.preview?.show ?? []) this.note(n, true);

    for (let i = 0; i < LANES; i++) {
      g.globalAlpha = 0.85; g.fillStyle = "#0b0d15"; g.fillRect(0, top + i * lane, 22, lane);
      g.globalAlpha = 1; g.fillStyle = "#a3a6bd"; g.textAlign = "center"; g.fillText(i < 8 ? i + 1 : "T", 11, top + (i + 0.5) * lane + 1);
    }
    if (this.drag?.to) {
      const { x, y, to } = this.drag;
      g.strokeStyle = "#eceaf4"; g.lineWidth = 1; g.strokeRect(x, y, to[0] - x, to[1] - y);
    }
    const c = this.x(host.first + host.cursor);
    g.fillStyle = "#fff"; g.fillRect(c - 0.75, 0, 1.5, h);
    g.beginPath(); g.moveTo(c - 6, 0); g.lineTo(c + 6, 0); g.lineTo(c, 8); g.fill();
  }

  span(range) { return range.map((r) => this.x(this.host.first + beatToSec(this.host.bpms, r))); }

  shade(g, h) {
    if (!this.host.range) return;
    const [a, b] = this.span(this.host.range);
    g.globalAlpha = 0.17; g.fillStyle = this.host.accent; g.fillRect(a, 0, b - a, h);
    g.globalAlpha = 1; g.fillRect(a, 0, 2, h); g.fillRect(b - 2, 0, 2, h);
  }

  grid(top) {
    const { g, host, w, h } = this, spacing = (step) => step * 60 / segment(host.bpms, 0, Math.max(0, this.left - host.first))[2] * this.zoom;
    let step = host.step;
    for (const coarser of [1, 4, 16, 64]) if (spacing(step) < 7 && coarser > step) step = coarser;
    const from = Math.max(0, Math.floor(this.beat(0) / step)), to = this.beat(w) / step;
    g.textAlign = "left"; g.textBaseline = "middle"; g.font = "600 12px Bahnschrift, sans-serif";
    let label = -100;
    for (let i = from; i <= to; i++) {
      const b = i * step, x = this.x(host.first + beatToSec(host.bpms, b)), near = (m) => Math.abs(b / m - Math.round(b / m)) < 1e-6;
      g.fillStyle = near(4) ? "#4d5679" : near(1) ? "#30374f" : "#1c2132";
      g.fillRect(Math.round(x), near(4) ? 0 : top - 6, 1, h);
      if (near(1) && (near(4) || spacing(1) > 60) && x - label > 46) {
        g.fillStyle = near(4) ? "#cfd2e6" : "#7a81a3";
        g.fillText(near(4) ? `${Math.round(b / 4) + 1}` : `${Math.floor(b / 4 + 1e-6) + 1}.${Math.round(b % 4) + 1}`, x + 5, 13);
        label = x;
      }
    }
    for (const [t, , bpm] of host.bpms) {
      const x = this.x(host.first + t);
      if (host.bpms.length > 1 && x > -60 && x < w) { g.fillStyle = "#ffbf3c"; g.fillRect(x, 0, 1, top); g.fillText(`${+bpm.toFixed(2)} BPM`, x + 5, RULER + 8); }
    }
  }

  note(n, selected) {
    const { g, zoom } = this, x = this.noteX(n), y = this.y(n.pos), r = Math.min(9, this.lane * 0.42);
    const color = n.brk ? COLOR.brk : n.slides.length ? COLOR.slide : isButton(n) ? COLOR.tap : COLOR.touch;
    for (const s of n.slides) {
      const a = x + s.delay * zoom, b = a + s.dur * zoom, to = this.y(String(s.segments.at(-1).end));
      g.strokeStyle = color; g.globalAlpha = 0.45; g.lineWidth = 1.5;
      g.setLineDash([3, 3]); g.beginPath(); g.moveTo(x, y); g.lineTo(a, y); g.stroke(); g.setLineDash([]);
      g.lineWidth = 3; g.beginPath(); g.moveTo(a, y); g.lineTo(b, to); g.stroke();
      g.globalAlpha = 1; g.fillStyle = color; g.fillRect(b - 1.5, to - 5, 3, 10);
    }
    if (n.dur) {
      g.globalAlpha = 0.5; g.fillStyle = color; g.beginPath(); g.roundRect(x, y - r * 0.6, Math.max(2, n.dur * zoom), r * 1.2, 4); g.fill();
      g.globalAlpha = 1; g.fillRect(x + n.dur * zoom - 2, y - r * 0.8, 3, r * 1.6);
    }
    g.globalAlpha = 1; g.fillStyle = color;
    g.beginPath();
    if (n.slides.length) for (let i = 0; i < 10; i++) { const a = i * Math.PI / 5, q = i % 2 ? r * 0.5 : r * 1.15; g.lineTo(x + Math.sin(a) * q, y - Math.cos(a) * q); }
    else if (!isButton(n)) { g.moveTo(x, y - r); g.lineTo(x + r, y); g.lineTo(x, y + r); g.lineTo(x - r, y); }
    else if (n.kind === "hold") g.roundRect(x - r * 0.6, y - r, r * 1.2, r * 2, 3);
    else g.arc(x, y, r * 0.85, 0, TAU);
    g.closePath(); g.fill();
    if (n.ex) { g.strokeStyle = "#ffffff99"; g.lineWidth = 3; g.stroke(); }
    if (selected) { g.strokeStyle = "#fff"; g.lineWidth = 2; g.stroke(); }
    if (!isButton(n)) { g.fillStyle = "#cfd2e6"; g.font = "600 10px Bahnschrift, sans-serif"; g.textAlign = "left"; g.fillText(n.pos, x + r + 2, y + 1); }
  }
}

// The other versions of the chart, one row each, on the timeline's clock and zoom. Drag along a row to pick a passage;
// drag a picked passage up onto the timeline to put it in the working chart.
class Tracks {
  // host adds: tracks [{ src, notes, color, range, heard }], listen(src), use()
  constructor(canvas, timeline, host) {
    Object.assign(this, { canvas, timeline, host, drag: null });
    canvas.addEventListener("pointerdown", (e) => this.down(e));
    canvas.addEventListener("pointermove", (e) => this.move(e));
    canvas.addEventListener("pointerup", (e) => this.end(this.over(e)));
    canvas.addEventListener("pointercancel", () => this.end(false));
    canvas.addEventListener("wheel", (e) => timeline.wheel(e), { passive: false });
  }

  row(e) { return this.host.tracks[Math.floor((e.clientY - this.canvas.getBoundingClientRect().top) / TRACK)]; }
  picked(track, beat) { const r = track?.range ?? this.host.range; return r && beat >= r[0] && beat < r[1]; }
  over(e) { const r = this.timeline.canvas.getBoundingClientRect(); return e.clientY < r.bottom && e.clientY > r.top && e.clientX > r.left; }

  down(e) {
    const track = this.row(e), [x] = this.timeline.at(e), from = this.timeline.beat(x);
    if (e.button || !track) return;
    this.canvas.setPointerCapture(e.pointerId);
    this.canvas.focus();
    this.drag = { x, from, clip: this.picked(track, from) };
    this.host.listen(track.src);
  }

  move(e) {
    const { drag, timeline } = this, [x] = timeline.at(e);
    if (!drag) { this.canvas.style.cursor = this.picked(this.row(e), timeline.beat(x)) ? "grab" : "text"; return; }
    if (drag.clip) {
      this.canvas.style.cursor = "grabbing";
      timeline.canvas.classList.toggle("drop", this.over(e));
    } else if (drag.moved ||= Math.abs(x - drag.x) > 4) this.host.setRange(...[drag.from, timeline.beat(x)].sort((a, b) => a - b));
  }

  end(dropped) {
    const { drag } = this;
    this.drag = null;
    this.canvas.style.cursor = "";
    this.timeline.canvas.classList.remove("drop");
    if (drag?.clip && dropped) this.host.use();
  }

  draw() {
    const { host, timeline } = this, g = sheet(this.canvas);
    if (!g) return;
    const w = this.canvas.clientWidth, h = this.canvas.clientHeight, lane = (TRACK - 10) / LANES;
    host.tracks.forEach(({ notes, color, range, heard }, i) => {
      const y = i * TRACK, [a, b] = range ? timeline.span(range) : notes.length ? [timeline.noteX(notes[0]) - 4, timeline.noteX(notes.at(-1)) + 8] : [0, 0];
      g.fillStyle = color;
      g.globalAlpha = heard ? 0.26 : 0.1; g.beginPath(); g.roundRect(a, y + 2, b - a, TRACK - 4, 5); g.fill();
      for (const n of notes) {
        const x = timeline.noteX(n), long = lengthOf(n) * timeline.zoom, at = y + 5 + timeline.laneOf(n.pos) * lane;
        if (x > w || x + long < -4) continue;
        if (long) { g.globalAlpha = heard ? 0.5 : 0.25; g.fillRect(x, at, long, lane - 0.5); }
        g.globalAlpha = heard ? 1 : 0.6; g.fillRect(x, at, 3, lane - 0.5);
      }
      g.globalAlpha = 1; g.fillStyle = "#10131c"; g.fillRect(0, y + TRACK - 1, w, 1);
    });
    timeline.shade(g, h);
    g.fillStyle = "#fff"; g.fillRect(timeline.x(host.first + host.cursor) - 0.75, 0, 1.5, h);
  }
}
