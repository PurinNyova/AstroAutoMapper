// Model downloads, and the model choice shared by whole-song generation in both places. value() is what generate.load_model accepts.
const REF_B = "runs/movement_ce/step_1000.pt", REF_C = "runs/movement_rank/step_2000.pt", BLENDS = [50, 35, 65];   // B percentages

const megabytes = (n) => `${Math.round(n / 1e6)} MB`;
const missing = () => downloads.filter((d) => !models.some((m) => m.path === d.path));

// Lists what can be downloaded and gets the chosen ones. Works on the start screen and inside the editor.
async function getModels(wanted = []) {
  const left = missing(), size = el("p", { className: "hint" });
  const rows = downloads.map((d) => {
    const here = !left.includes(d), check = el("input", { type: "checkbox", checked: here || wanted.includes(d.path), disabled: here, onchange: () => show() });
    return { d, check, here, node: el("label", {}, check, el("span", {}, d.name, el("small", { textContent: d.about })), el("em", { textContent: here ? "Installed" : megabytes(d.bytes) })) };
  });
  const picked = () => rows.filter((r) => !r.here && r.check.checked).map((r) => r.d);
  const show = () => { const p = picked(); size.textContent = !left.length ? "You have all of them." : p.length ? `${megabytes(p.reduce((s, d) => s + d.bytes, 0))} to download from GitHub.` : "Pick what you want. You can come back for more."; };
  show();
  const go = await ask("Models", ["Models write notes for you. Charts you make by hand need none.", el("div", { className: "downloads" }, ...rows.map((r) => r.node)), size],
    left.length ? [["Close", false], ["Download", true, true]] : [["Close", false, true]]);
  const chosen = picked();
  if (!go || !chosen.length) return;
  if (running) throw "Wait for the current job to finish, or cancel it.";
  const label = `Downloading ${chosen.length === 1 ? chosen[0].name : `${chosen.length} models`}`, request = { paths: chosen.map((d) => d.path) };
  if (editing()) {
    const done = await editorJob(label, "download", request).finally(loadModels);
    if (ed.state) renderPassage();
    if (done) toast("Ready to use.");
    return;
  }
  try { await job(label, "bridge_job", { command: "download", request }); await setup(); toast("Ready to use."); }
  catch (e) { await loadModels(); failed(e, guard(() => getModels(request.paths))); }
}

function modelPicker(host, list, chosen = "checkpoints/best.pt") {
  if (!list.some((m) => m.path === chosen)) chosen = list[0]?.path;
  const rows = list.map((m) => {
    const check = el("input", { type: "checkbox", checked: m.path === chosen });
    const share = el("input", { type: "number", min: 1, max: 99, value: 50, ariaLabel: `${m.name} share in percent` });
    check.onchange = () => { even(); show(); };
    share.oninput = show;
    return { m, check, share, node: el("label", { title: m.path }, check, el("span", {}, m.name, el("small", { textContent: m.path })), share, el("i", { textContent: "%" })) };
  });
  const on = () => rows.filter((r) => r.check.checked), note = el("p", { className: "hint" });
  const even = () => on().forEach((r, i, a) => { r.share.value = Math.floor(100 / a.length) + (i < 100 % a.length); });
  function show() {
    const picked = on(), sum = picked.reduce((s, r) => s + +r.share.value, 0);
    for (const r of rows) r.node.classList.toggle("blend", picked.length > 1 && r.check.checked);
    note.textContent = picked.length > 1 && sum !== 100 ? `Shares add up to ${sum}%; they are scaled to 100%.` : "";
  }
  const preset = (b) => el("button", { type: "button", textContent: `B ${b} / C ${100 - b}`, onclick: () => {
    for (const r of rows) { r.check.checked = [REF_B, REF_C].includes(r.m.path); r.share.value = r.m.path === REF_B ? b : 100 - b; }
    show();
  } });
  const presets = [REF_B, REF_C].every((p) => list.some((m) => m.path === p)) ? [el("div", { className: "presets" }, ...BLENDS.map(preset))] : [];
  host.replaceChildren(...presets, ...rows.map((r) => r.node), note);
  show();
  return { value: () => { const p = on(); return p.length > 1 ? p.map((r) => `${r.m.path}@${Math.max(1, +r.share.value || 1)}`).join(",") : p[0]?.m.path ?? ""; } };
}

const modelName = (path) => models.find((m) => m.path === path)?.name ?? path;

function recipeName(recipe) {
  const m = recipe.models;
  return m.length > 1 ? `Blend · ${m.map((x) => `${modelName(x.path).split(" · ")[0]} ${Math.round(x.weight)}`).join(" / ")}` : modelName(m[0].path);
}

// Everything needed to make the same take again.
function recipeText(recipe) {
  if (!recipe) return "No recipe recorded in this file";
  const parts = recipe.models.map((m) => `${recipe.models.length > 1 ? `${m.weight}% ` : ""}${m.path}${m.sha ? ` (${m.sha})` : ""}`);
  return [...parts, `seed ${recipe.seed}`, recipe.temperature != null && `variety ${recipe.temperature}`, recipe.touch === false && "no touch notes",
    recipe.charter && `style ${recipe.charter}`, recipe.maxRepeat && `repeat limit ${recipe.maxRepeat}`, recipe.from && `from the ${recipe.from}`].filter(Boolean).join("\n");
}
