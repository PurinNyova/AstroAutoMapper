const { core: { invoke, convertFileSrc }, event: { listen }, webview, dialog, window: appWindow } = window.__TAURI__;
const $ = (id) => document.getElementById(id);

const SLOTS = [["easy", "Easy", "3"], ["basic", "Basic", "6"], ["advanced", "Advanced", "8"],
  ["expert", "Expert", "11"], ["master", "Master", "13"], ["remaster", "Re:Master", "14"]];
const LEVELS = ["1", "2", "3", "4", "5", "6"];
for (let i = 7; i < 15; i++) LEVELS.push(`${i}`, `${i}+`);
const AUDIO = ["mp3", "wav", "flac", "ogg", "m4a", "aac", "opus"];
const FLAGS = { hands: "needs three hands", jack: "very fast repeat", jump: "very fast jump", slide_tap: "tap under a slide", density: "denser than usual for this level" };

const ring = new Ring($("ring"));
const audio = $("audio");
let song = null, chart = null, folder = null, running = false, levelTouched = false, log = [];
let models = [], downloads = [], picker = null, onStep = () => {};

const bridge = async (command, request = {}) => JSON.parse(await invoke("bridge", { command, request }));

// ---------- helpers
function el(tag, props = {}, ...children) {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...children);
  return e;
}

function toast(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { $("toast").hidden = true; }, 6000);
}

const guard = (fn) => async (...args) => { try { await fn(...args); } catch (e) { toast(String(e)); } };

function view(name, big = "", small = "", action = null) {
  document.querySelector("main").dataset.view = ring.mode = name;
  $("centre-big").textContent = big;
  $("centre-small").textContent = small;
  $("centre-action").hidden = !action;
  if (action) [$("centre-action").textContent, $("centre-action").onclick] = action;
  $("centre-alt").hidden = name !== "idle" || !canEdit;
  if (name !== "chart") audio.pause();
}

function tab(name) {
  for (const t of ["create", "library"]) {
    $(t).hidden = t !== name;
    $(`tab-${t}`).setAttribute("aria-selected", t === name);
  }
}
$("tab-create").onclick = () => tab("create");
$("tab-library").onclick = () => tab("library");

// ---------- form
for (const [id, name, level] of SLOTS) {
  const input = el("input", { type: "radio", name: "slot", value: id, checked: id === "master" });
  input.onchange = () => {
    document.body.dataset.slot = id;
    if (!levelTouched) setLevel(level);
  };
  const label = el("label", {}, input, el("span", { textContent: name }));
  label.dataset.slot = id;
  $("slots").append(label);
}

function setLevel(level) {
  $("level").value = LEVELS.indexOf(level);
  $("level-out").textContent = level;
  $("level").setAttribute("aria-valuetext", level);
}
$("level").max = LEVELS.length - 1;
$("level").oninput = () => { levelTouched = true; setLevel(LEVELS[$("level").value]); };
setLevel("13");

function setSlot(slot) {
  document.querySelector(`[name=slot][value=${slot}]`).checked = true;
  document.body.dataset.slot = slot;
}

const timing = () => document.querySelector("[name=timing]:checked").value;
function setTiming(value) {
  document.querySelector(`[name=timing][value=${value}]`).checked = true;
  $("manual").hidden = value === "auto";
}
for (const r of document.getElementsByName("timing")) r.onchange = () => setTiming(r.value);
for (const b of document.querySelectorAll("[data-scale]")) b.onclick = () => { if ($("bpm").value) $("bpm").value = Math.round($("bpm").value * b.dataset.scale); };

const showTemperature = () => { $("temperature-out").textContent = (+$("temperature").value).toFixed(2); };
const showRepeat = () => { $("repeat-out").textContent = +$("repeat").value ? `after ${$("repeat").value}` : "off"; };
($("temperature").oninput = showTemperature)();
($("repeat").oninput = showRepeat)();
const shuffle = () => { $("seed").value = Math.floor(Math.random() * 100000); };
$("dice").onclick = shuffle;

function setSong(path) {
  const file = path.split(/[\\/]/).pop(), dot = file.lastIndexOf("."), stem = dot > 0 ? file.slice(0, dot) : file;
  if (!AUDIO.includes(file.slice(dot + 1).toLowerCase())) return toast("That file isn't a supported audio format.");
  song = path;
  $("song-name").textContent = file;
  $("song-hint").textContent = "Click to choose a different song";
  const [artist, ...title] = stem.split(" - ");
  $("title").value = title.length ? title.join(" - ") : stem;
  $("artist").value = title.length ? artist : "";
  tab("create");
  if (!running && ready) view("idle", "Ready when you are", "Pick a difficulty, then generate the chart.");
}

const chooseSong = guard(async () => {
  const path = await dialog.open({ filters: [{ name: "Audio", extensions: AUDIO }] });
  if (path) setSong(path);
});
$("song").onclick = chooseSong;

webview.getCurrentWebview().onDragDropEvent(({ payload }) => {
  if (payload.type === "enter") document.body.classList.add("dropping");
  if (payload.type === "leave" || payload.type === "drop") document.body.classList.remove("dropping");
  if (payload.type !== "drop" || !payload.paths.length) return;
  if (editing()) importTakes(payload.paths);
  else if (/\.(adx|zip)$/i.test(payload.paths[0]) || !/\.\w{2,4}$/.test(payload.paths[0])) openInEditor(payload.paths[0]);
  else setSong(payload.paths[0]);
});

// ---------- running jobs
listen("log", ({ payload: line }) => {
  log.push(line);
  if (log.length > 400) log.shift();
  $("log").textContent = log.join("\n");
  $("log").scrollTop = $("log").scrollHeight;
  onStep(line);
  const step = line.match(/^window (\d+)\/(\d+)/), percent = line.match(/^\s*(\d+)%\|/);
  if (step || percent) {
    ring.progress = step ? step[1] / step[2] : percent[1] / 100;
    $("centre-big").textContent = `${Math.round(ring.progress * 100)}%`;
    if (step) $("centre-small").textContent = "Placing notes";
  } else if (line.startsWith("timing:")) {
    const bpms = line.match(/bpm=\[(.*)\]/)[1].split(", ").map((b) => Math.round(b));
    $("centre-small").textContent = bpms.length > 1 ? `Found ${bpms.length} tempo sections. Loading the model` : `${bpms[0]} BPM. Loading the model`;
  }
});

async function job(label, command, args) {
  running = true;
  log = [];
  ring.progress = ring.shown = 0;
  $("log-box").hidden = false;
  $("go").textContent = "Cancel";
  $("go").classList.add("running");
  view("busy", "…", label);
  try {
    return await invoke(command, args);
  } finally {
    running = false;
    $("go").textContent = "Generate chart";
    $("go").classList.remove("running");
  }
}

// The useful line of a failed job: Python ends with the message it wants shown.
const failure = (error) => error === "failed" ? log.at(-1) ?? "Unknown error" : String(error);

function failed(error, retry) {
  if (error === "cancelled") return view("idle", "Cancelled", "Nothing was saved.", ["Try again", retry]);
  const reason = error === "failed" ? log.findLast((l) => /^\w*(Error|Exception)\b|^error/i.test(l)) ?? log.at(-1) : error;
  view("idle", "That didn't work", reason ?? "Unknown error", ["Try again", retry]);
}

async function generate() {
  if (!song) return chooseSong();
  if (!picker.value()) return toast("Pick at least one model under More options.");
  const manual = timing() === "manual";
  if (manual && !(+$("bpm").value > 0)) { $("bpm").focus(); return toast("Enter the song's BPM, or let the app detect it."); }
  const options = {
    audio: song,
    title: $("title").value.trim() || "Untitled",
    artist: $("artist").value.trim(),
    slot: document.body.dataset.slot,
    level: LEVELS[$("level").value],
    bpm: manual ? +$("bpm").value : null,
    first: manual ? +$("first").value : null,
    touch: $("touch").checked,
    charter: $("charter").value,
    checkpoint: picker.value(),
    seed: Math.min(4294967295, Math.max(0, Math.floor($("seed").value))),
    temperature: +$("temperature").value,
    maxRepeat: +$("repeat").value,
  };
  let name;
  try {
    name = await job(manual ? "Loading the model" : "Listening for the beat", "generate", { options });
  } catch (e) { return failed(e, generate); }
  try {
    await refreshLibrary();
    await openChart(name);
  } catch (e) { view("idle", "Chart saved", `The preview could not open it: ${e}`, ["Open folder", () => invoke("reveal", { folder: name })]); }
}

$("create").onsubmit = (e) => {
  e.preventDefault();
  if (running) invoke("cancel");
  else if (!ready) canEdit ? guard(getModels)([FIRST_MODEL]) : toast("Finish the setup step on the right first.");
  else generate();
};

// ---------- library
async function refreshLibrary() {
  const charts = await invoke("library");
  $("count").textContent = charts.length || "";
  $("no-charts").hidden = charts.length > 0;
  $("charts").replaceChildren(...charts.map((c) => {
    const slot = [6, 5, 4, 3, 2, 1].find((i) => c[`lv_${i}`]) ?? 5;
    const badge = el("span", { className: "badge", textContent: c[`lv_${slot}`] ?? "?" });
    badge.dataset.slot = SLOTS[slot - 1][0];
    const b = el("button", { onclick: guard(() => running ? toast("Wait for the current chart to finish, or cancel it.") : openChart(c.folder)) },
      badge, el("div", {}, el("b", { textContent: c.title || c.folder }), el("small", { textContent: (c.project ? "Edited · " : "") + (c.artist ?? "") })));
    b.dataset.folder = c.folder;
    return el("li", {}, b);
  }));
}

async function openChart(name) {
  const c = await bridge("read", { folder: name });
  if (running) return;
  chart = c;
  folder = name;
  const slots = Object.keys(c.charts);
  $("now-slots").replaceChildren(...(slots.length > 1 ? slots : []).map((s) => {
    const b = el("button", { textContent: `${SLOTS[s - 1]?.[1] ?? "Utage"} ${c.charts[s].level}`, onclick: guard(() => showSlot(s)) });
    b.dataset.slot = SLOTS[s - 1]?.[0] ?? "remaster";
    b.dataset.n = s;
    return b;
  }));
  audio.src = c.audio ? convertFileSrc(c.audio) : "";
  showSlot(slots.at(-1));
}

function showSlot(slot) {
  const song = chart, c = { ...song.charts[slot], slot: +slot, title: song.title, artist: song.artist, first: song.first };
  if (c.error) throw `This difficulty could not be read: ${c.error}`;
  c.notes = flatten(c);
  chart = { ...song, ...c };
  for (const b of $("now-slots").children) b.setAttribute("aria-pressed", b.dataset.n === slot);
  const name = song.folder;
  for (const b of $("charts").querySelectorAll("button")) b.setAttribute("aria-current", b.dataset.folder === name);
  setSlot(SLOTS[c.slot - 1]?.[0] ?? "remaster");
  setLevel(LEVELS.includes(c.level) ? c.level : "13");
  $("now-level").textContent = c.level;
  $("now-title").textContent = c.title;
  $("now-artist").textContent = c.artist;

  const count = (f) => c.notes.filter(f).length, bpms = c.bpms.map((b) => Math.round(b[2]));
  const lo = Math.min(...bpms), hi = Math.max(...bpms);
  const stats = [["Notes", c.notes.length], ["Tap", count((n) => n.kind === "tap")], ["Hold", count((n) => n.kind.endsWith("hold"))],
    ["Slide", count((n) => n.kind === "slide")], ["Touch", count((n) => n.kind === "touch")], ["Break", count((n) => n.brk)],
    ["BPM", lo === hi ? lo : `${lo}–${hi}`]];
  $("stats").replaceChildren(...stats.map(([k, v]) => el("div", {}, el("dt", { textContent: k }), el("dd", { textContent: v }))));
  const flags = Object.entries(c.flags).map(([k, n]) => k === "density" ? FLAGS[k] : `${n}× ${FLAGS[k] ?? k}`);
  $("flags").textContent = flags.length ? `Worth a play-test: ${flags.join(", ")}` : "No awkward spots found";

  ring.load(c.notes);
  hits = [...new Set(c.notes.map((n) => n.t + c.first))];
  ring.time = () => audio.currentTime - c.first;
  view("chart");
  resetTicks();
  drawDensity();
}

$("remix").onclick = () => {
  setSong(chart.audio);
  $("title").value = chart.title;
  $("artist").value = chart.artist;
  levelTouched = true;
  // a song with tempo changes needs detection again; one BPM would not fit it
  if (chart.bpms.length === 1) { setTiming("manual"); $("bpm").value = Math.round(chart.bpms[0][2]); $("first").value = chart.first; }
  else setTiming("auto");
  shuffle();
};
$("reveal").onclick = guard(() => invoke("reveal", { folder }));
$("export").onclick = guard(async () => {
  const dest = await dialog.save({ defaultPath: `${folder}.adx`, filters: [{ name: "AstroDX chart", extensions: ["adx"] }] });
  if (!dest) return;
  await bridge("pack", { folder, dest });
  toast("Exported. Open the file with AstroDX to import it.");
});

// ---------- playback
let hits = [], nextHit = 0, sound = null;
const resetTicks = () => { nextHit = hits.findIndex((t) => t >= audio.currentTime); if (nextHit < 0) nextHit = hits.length; };

function tick(delay) {
  const at = sound.currentTime + Math.max(0, delay), osc = sound.createOscillator(), gain = sound.createGain();
  osc.frequency.setValueAtTime(2100, at);
  osc.frequency.exponentialRampToValueAtTime(900, at + 0.03);
  gain.gain.setValueAtTime(0.35 * audio.volume, at);
  gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.05);
  osc.connect(gain).connect(sound.destination);
  osc.start(at);
  osc.stop(at + 0.06);
}

function drawDensity() {
  const c = $("density"), g = c.getContext("2d"), w = c.clientWidth, h = c.clientHeight;
  if (!chart || !w) return;
  c.width = w * devicePixelRatio; c.height = h * devicePixelRatio;
  g.scale(devicePixelRatio, devicePixelRatio);
  const length = audio.duration || hits.at(-1) + 2 || 1, bins = Array(Math.floor(w / 5)).fill(0);
  for (const n of chart.notes) bins[Math.min(bins.length - 1, Math.max(0, Math.floor((n.t + chart.first) / length * bins.length)))]++;
  const top = Math.max(...bins, 1), played = audio.currentTime / length * bins.length;
  bins.forEach((n, i) => {
    const bar = 3 + (h - 3) * n / top;
    g.fillStyle = i < played ? ring.accent : "#3a415c";
    g.beginPath(); g.roundRect(i * 5, h - bar, 3, bar, 1.5); g.fill();
  });
}

function loop() {
  requestAnimationFrame(loop);
  if (ring.mode !== "chart") return;
  const now = audio.currentTime;
  if (!audio.paused) {
    while (nextHit < hits.length && hits[nextHit] < now + 0.08) {
      if ($("ticks").checked) tick(hits[nextHit] - now);
      nextHit++;
    }
    if (document.activeElement !== $("seek") || !$("seek").matches(":active")) $("seek").value = now;
  }
  $("clock").textContent = `${Math.floor(now / 60)}:${String(Math.floor(now % 60)).padStart(2, "0")}`;
  drawDensity();
}
loop();

const playPause = () => {
  sound ??= new AudioContext();
  if (audio.paused) audio.play().catch((e) => toast(`Can't play this song: ${e.message}`)); else audio.pause();
};
$("play").onclick = playPause;
audio.onplay = audio.onpause = () => {
  $("play").classList.toggle("playing", !audio.paused);
  $("play").setAttribute("aria-label", audio.paused ? "Play" : "Pause");
};
audio.onloadedmetadata = () => { $("seek").max = audio.duration; };
audio.onseeked = resetTicks;
$("seek").oninput = () => { audio.currentTime = $("seek").value; };
$("speed").oninput = () => { ring.speed = +$("speed").value; };
($("volume").oninput = () => { audio.volume = +$("volume").value; })();
addEventListener("keydown", (e) => {
  if (e.code === "Space" && ring.mode === "chart" && !e.target.closest("input, select, button, summary")) { e.preventDefault(); playPause(); }
});

// ---------- start
const FIRST_MODEL = "checkpoints/best.pt";
let ready = false, canEdit = false;

async function loadModels() {
  const s = await invoke("status");
  ({ models, downloads } = s);
  const usable = models.filter((m) => !m.inpaint), keep = usable.length ? picker?.value() : "";
  picker = modelPicker($("models"), usable, keep || FIRST_MODEL);
  canEdit = s.project && s.uv;
  ready = canEdit && usable.length > 0;
  $("get-models").hidden = !canEdit || !missing().length;
  return s;
}

const setup = guard(async () => {
  const s = await loadModels();
  $("charter").replaceChildren($("charter").options[0], ...s.charters.map((c) => el("option", { textContent: c, value: c })));
  if (!s.project) return view("idle", "Project not found", "Keep this program inside the AstroAutoMapper folder, next to generate.py.");
  await refreshLibrary();
  if (!s.uv) return view("idle", "One thing to install", "AstroMapper needs uv. Run “winget install astral-sh.uv” in a terminal, then restart this app.");
  if (!ready) return view("idle", "Get a model", "It writes charts for you. The first time, Python packages are installed too, which can take several minutes.", ["Get models", guard(() => getModels([FIRST_MODEL]))]);
  view("idle", "Drop a song here", "and get a playable AstroDX chart", ["Choose a song", chooseSong]);
});
