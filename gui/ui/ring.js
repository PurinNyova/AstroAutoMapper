// The ring: an idle ornament, the progress display and the chart preview.
// Positions and slide paths come from chart.js.
const COLOR = { tap: "#ff78ad", each: "#ffd84d", brk: "#ff8b3d", slide: "#58c8ff", touch: "#4fe0d2" };
const TAU = Math.PI * 2;
const calm = matchMedia("(prefers-reduced-motion: reduce)");

class Ring {
  constructor(canvas) {
    this.canvas = canvas;
    this.g = canvas.getContext("2d");
    this.mode = "idle";
    this.progress = 0;
    this.shown = 0;
    this.speed = 1.2;
    this.notes = [];
    this.targets = [];     // positions to label while editing
    this.paused = false;   // a paused editor keeps the note under the cursor visible
    this.time = () => 0;
    new ResizeObserver(() => {
      canvas.width = canvas.clientWidth * devicePixelRatio;
      canvas.height = canvas.clientHeight * devicePixelRatio;
    }).observe(canvas);
    const frame = (ms) => { this.draw(ms / 1000); requestAnimationFrame(frame); };
    requestAnimationFrame(frame);
  }

  load(notes) {
    const same = (n, m) => m && Math.abs(n.t - m.t) < NEAR;
    this.notes = notes.map((n, i) => ({ ...n, dur: n.dur || 0, button: isButton(n) ? +n.pos : 0, at: xy(n.pos),
      each: same(n, notes[i - 1]) || same(n, notes[i + 1]), slides: n.slides.flatMap((s) => paths(n, s).map((path) => ({ ...s, path }))) }));
  }

  draw(sec) {
    const { g, canvas } = this;
    const w = canvas.width / devicePixelRatio, h = canvas.height / devicePixelRatio;
    if (!canvas.clientWidth) return;
    const R = this.R = Math.min(w, h) * 0.43;
    this.accent = getComputedStyle(document.body).getPropertyValue("--accent");
    g.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0);
    g.clearRect(0, 0, w, h);
    g.translate(w / 2, h / 2);
    g.lineCap = g.lineJoin = "round";
    if (this.mode === "chart") this.drawChart(this.time());
    else if (this.mode === "busy") this.drawBusy(sec);
    else this.drawIdle(calm.matches ? 0 : sec);
    g.globalAlpha = 1;
  }

  frame(lit = () => 0) {
    const { g, R } = this;
    g.globalAlpha = 1;
    g.fillStyle = "#0b0d15";
    circle(g, 0, 0, R); g.fill();
    for (let i = 0; i < 8; i++) {
      const a = (i * 45 - 90) * Math.PI / 180, glow = lit(i);
      g.beginPath(); g.arc(0, 0, R, a + 0.04, a + Math.PI / 4 - 0.04);
      g.globalAlpha = 1; g.strokeStyle = "#343b54"; g.lineWidth = 3; g.stroke();
      if (glow > 0) { g.globalAlpha = glow; g.strokeStyle = this.accent; g.lineWidth = 3 + 5 * glow; g.stroke(); }
    }
    for (let i = 1; i <= 8; i++) {
      const [x, y] = xy(String(i));
      g.globalAlpha = 1; g.fillStyle = "#eceaf4";
      circle(g, x * R, -y * R, 4); g.fill();
    }
  }

  drawIdle(sec) {
    const { g, R } = this;
    this.frame((i) => Math.max(0, Math.cos(sec * 0.8 - i * Math.PI / 4)) ** 6);
    // notes drift outward on a slow loop, one button after another
    for (let i = 0; i < 16; i++) {
      const p = (sec * 0.11 + i / 16) % 1, a = ((i * 3) % 8 * 45 - 67.5) * Math.PI / 180, r = (0.52 + 0.48 * p) * R;
      g.globalAlpha = Math.sin(p * Math.PI) * 0.75;
      const color = [COLOR.tap, COLOR.slide, COLOR.tap, COLOR.each][i % 4];
      const x = Math.cos(a) * r, y = Math.sin(a) * r, s = R * 0.05;
      if (i % 4 === 1) this.star(x, y, s, color, sec); else this.donut(x, y, s, color);
    }
  }

  drawBusy(sec) {
    const { g, R } = this;
    this.shown += (this.progress - this.shown) * 0.08;
    this.frame();
    g.globalAlpha = 1; g.strokeStyle = this.accent; g.lineWidth = 9;
    if (this.shown > 0.002) { g.beginPath(); g.arc(0, 0, R, -Math.PI / 2, -Math.PI / 2 + TAU * this.shown); g.stroke(); }
    const t = calm.matches ? 0.5 : sec;
    for (let i = 0; i < 3; i++) {
      const p = (t * 0.45 + i / 3) % 1;
      g.globalAlpha = (1 - p) * 0.35; g.lineWidth = 2;
      circle(g, 0, 0, R * (0.4 + 0.58 * p)); g.stroke();
    }
  }

  drawChart(now) {
    const { g, R } = this, lead = 1 / this.speed;
    const glow = Array(8).fill(0);
    for (const n of this.notes) {
      const age = now - n.t;
      if (n.button && age >= 0 && age < Math.max(n.dur, 0) + 0.2) glow[n.button - 1] = Math.max(glow[n.button - 1], age < n.dur ? 0.9 : 1 - (age - n.dur) / 0.2);
    }
    this.frame((i) => glow[i]);
    g.globalAlpha = 0.5; g.strokeStyle = "#232940"; g.lineWidth = 1;
    for (const r of [0.25, 0.62]) { circle(g, 0, 0, R * r); g.stroke(); }
    g.font = "600 12px Bahnschrift, sans-serif"; g.textAlign = "center"; g.textBaseline = "middle";
    for (const pos of this.targets) {
      const [x, y] = xy(pos), out = pos.length === 1 && pos !== "C" ? 1.09 : 1;
      if (out === 1) { g.globalAlpha = 0.9; g.strokeStyle = "#4a5375"; circle(g, x * R, -y * R, 13); g.stroke(); }
      g.globalAlpha = 1; g.fillStyle = "#a3a6bd"; g.fillText(pos, x * R * out, -y * R * out);
    }

    const live = this.notes.filter((n) => n.t - now < lead && now < n.t + Math.max(n.dur, ...n.slides.map((s) => s.delay + s.dur)) + 0.3);
    for (const n of live) for (const s of n.slides) this.slide(n, s, now, lead);
    for (const n of live.reverse()) (n.button ? this.tap : this.touch).call(this, n, now, lead);
  }

  grace() { return this.paused ? 0.004 : 0; }

  color(n) { return n.brk ? COLOR.brk : n.each ? COLOR.each : n.kind === "slide" ? COLOR.slide : n.button ? COLOR.tap : COLOR.touch; }

  tap(n, now, lead) {
    const { g, R } = this, color = this.color(n), size = R * 0.085;
    const [x, y] = [n.at[0] * R, -n.at[1] * R];
    const at = (t) => 0.25 + 0.75 * Math.min(1, Math.max(0, (1 - (t - now) / lead - 0.25) / 0.75));
    const grow = Math.min(1, (1 - (n.t - now) / lead) / 0.25);
    if (now > n.t + n.dur + this.grace()) return this.burst(x, y, now - n.t - n.dur, color);
    const head = at(n.t);
    g.globalAlpha = grow;
    if (n.ex) { g.fillStyle = color; g.globalAlpha = grow * 0.25; circle(g, x * head, y * head, size * 1.6); g.fill(); g.globalAlpha = grow; }
    if (n.dur) {
      const tail = at(n.t + n.dur);
      for (const [width, style] of [[2.1, "#fff"], [1.75, color], [0.9, "#0b0d15"]]) {
        g.strokeStyle = style; g.lineWidth = size * width;
        line(g, x * tail, y * tail, x * head, y * head);
      }
    } else if (n.kind === "slide") this.star(x * head, y * head, size * 1.15, color, now * 3);
    else this.donut(x * head, y * head, size, color);
  }

  touch(n, now, lead) {
    const { g, R } = this, color = this.color(n);
    const x = n.at[0] * R, y = -n.at[1] * R, s = R * 0.075;
    if (now > n.t + n.dur + this.grace()) return this.burst(x, y, now - n.t - n.dur, color);
    const p = Math.min(1, 1 - (n.t - now) / lead), gap = (1 - p) * R * 0.11 + 2;
    g.globalAlpha = Math.min(1, p * 2.5);
    g.strokeStyle = color; g.lineWidth = 4;
    for (let i = 0; i < 4; i++) {
      g.save(); g.translate(x, y); g.rotate(i * Math.PI / 2);
      g.beginPath(); g.moveTo(-s * 0.8, -gap - s); g.lineTo(0, -gap); g.lineTo(s * 0.8, -gap - s); g.closePath(); g.stroke();
      g.restore();
    }
    g.fillStyle = "#fff"; circle(g, x, y, 3.5); g.fill();
    if (n.dur && now > n.t) {
      g.lineWidth = 6; g.beginPath(); g.arc(x, y, s * 1.9, -Math.PI / 2, -Math.PI / 2 + TAU * (now - n.t) / n.dur); g.stroke();
    }
  }

  slide(n, s, now, lead) {
    const { g, R } = this, start = n.t + s.delay, done = (now - start) / s.dur;
    if (done >= 1) return;
    const color = n.brk ? COLOR.brk : n.each ? COLOR.each : COLOR.slide, a = R * 0.04;
    g.globalAlpha = Math.min(1, 1 - (n.t - now) / lead) * 0.85;
    g.strokeStyle = color; g.lineWidth = R * 0.016;
    const head = Math.max(0, done) * (s.path.length - 1);
    for (let i = Math.ceil(head) + 1; i < s.path.length; i++) {
      const [x, y, dir] = s.path[i];
      g.save(); g.translate(x * R, -y * R); g.rotate(-dir);
      g.beginPath(); g.moveTo(-a, -a * 1.3); g.lineTo(0, 0); g.lineTo(-a, a * 1.3); g.stroke();
      g.restore();
    }
    if (now < n.t) return;
    const i = Math.min(s.path.length - 2, Math.floor(head)), f = head - i, p = s.path[i], q = s.path[i + 1];
    g.globalAlpha = 1;
    this.star((p[0] + (q[0] - p[0]) * f) * R, -(p[1] + (q[1] - p[1]) * f) * R, R * 0.095, color, now * 3);
  }

  donut(x, y, s, color) {
    const { g } = this;
    g.strokeStyle = "#fff"; g.lineWidth = s * 0.72; circle(g, x, y, s * 0.72); g.stroke();
    g.strokeStyle = color; g.lineWidth = s * 0.5; g.stroke();
  }

  star(x, y, s, color, spin) {
    const { g } = this;
    g.beginPath();
    for (let i = 0; i < 10; i++) {
      const a = spin + i * Math.PI / 5, r = i % 2 ? s * 0.55 : s * 1.15;
      g.lineTo(x + Math.sin(a) * r, y - Math.cos(a) * r);
    }
    g.closePath();
    g.fillStyle = "#0b0d15"; g.fill();
    g.strokeStyle = "#fff"; g.lineWidth = s * 0.46; g.stroke();
    g.strokeStyle = color; g.lineWidth = s * 0.3; g.stroke();
  }

  burst(x, y, age, color) {
    const { g, R } = this, p = age / 0.28;
    if (p >= 1) return;
    g.globalAlpha = (1 - p) ** 2; g.strokeStyle = color; g.lineWidth = R * 0.03 * (1 - p) + 1;
    circle(g, x, y, R * (0.07 + 0.11 * p)); g.stroke();
  }
}

function circle(g, x, y, r) { g.beginPath(); g.arc(x, y, r, 0, TAU); }
function line(g, x1, y1, x2, y2) { g.beginPath(); g.moveTo(x1, y1); g.lineTo(x2, y2); g.stroke(); }

// One path per star. A fan sends three.
const pathCache = new WeakMap();
function paths(n, s) {
  let found = pathCache.get(s);
  if (!found || found.pos !== n.pos) {
    const last = s.segments.at(-1), ends = last.shape === "fan" ? [0, 1, -1] : [0];
    const list = ends.map((k) => resample(slidePath(n, { segments: [...s.segments.slice(0, -1), { ...last, end: turn(last.end, k) }] })));
    pathCache.set(s, found = { pos: n.pos, list });
  }
  return found.list;
}

// Polyline -> points at an even spacing as [x, y, direction], so the star moves at constant speed.
function resample(pts, step = 0.075) {
  const legs = [];
  let total = 0;
  for (let i = 1; i < pts.length; i++) {
    const [ax, ay] = pts[i - 1], [bx, by] = pts[i], len = Math.hypot(bx - ax, by - ay);
    if (len > 1e-6) { legs.push({ ax, ay, bx, by, len, from: total }); total += len; }
  }
  const n = Math.max(2, Math.round(total / step)), out = [];
  for (let i = 0, j = 0; i <= n; i++) {
    const d = total * i / n;
    while (j < legs.length - 1 && d > legs[j].from + legs[j].len) j++;
    const l = legs[j], f = (d - l.from) / l.len;
    out.push([l.ax + (l.bx - l.ax) * f, l.ay + (l.by - l.ay) * f, Math.atan2(l.by - l.ay, l.bx - l.ax)]);
  }
  return out;
}
