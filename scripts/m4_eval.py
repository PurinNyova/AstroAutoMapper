"""M4: evaluate a checkpoint on held-out (test-split) songs.
usage: m4_eval.py checkpoint [n_charts] [--m1]   (--m1: use estimated timing instead of the chart's tempo map)
Metrics: validity (serialize->parse ok and equal), onset F1 (±1/16 beat, ±50 ms), note-type distribution
distance (JS), density-vs-level Spearman, playability violation rate (generated vs reference)."""
import json, random, sys, time
import numpy as np
import torch
from scipy.stats import spearmanr
from astromapper import tokens as T, timing
from astromapper.generate import generate, load_model, segs_to_bpms
from astromapper.playability import check, level_num
from astromapper.simai import charts_equal, parse_chart, serialize_chart

ckpt = sys.argv[1]
n = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 40
use_m1 = "--m1" in sys.argv
charts = [c for c in torch.load("cache/charts.pt", weights_only=False) if c["split"] == "test" and c["slot"] <= 6]
random.Random(0).shuffle(charts)
model = load_model(ckpt)
TYPES = ["tap", "hold", "slide", "touch", "touch_hold", "brk", "ex", "firework"]


def type_hist(ch):
    h = dict.fromkeys(TYPES, 0)
    for g in ch.groups:
        for nt in g.notes:
            h[nt.kind] += 1; h["brk"] += nt.brk; h["ex"] += nt.ex; h["firework"] += nt.firework
    return np.array([h[k] for k in TYPES], float)


def js(p, q):
    p, q = p / max(p.sum(), 1), q / max(q.sum(), 1)
    m = (p + q) / 2
    kl = lambda a, b: float(np.sum(np.where(a > 0, a * np.log2(np.maximum(a, 1e-12) / np.maximum(b, 1e-12)), 0)))
    return (kl(p, m) + kl(q, m)) / 2


def f1(est, ref, tol):
    est, ref = np.sort(est), np.sort(ref)
    if not len(est) or not len(ref):
        return 0.0
    i = j = hit = 0
    while i < len(est) and j < len(ref):   # greedy one-to-one matching of sorted onsets
        d = est[i] - ref[j]
        if abs(d) <= tol: hit += 1; i += 1; j += 1
        elif d < 0: i += 1
        else: j += 1
    return 2 * hit / (len(est) + len(ref))


rows, ref_hist, gen_hist, gen_texts = [], np.zeros(len(TYPES)), np.zeros(len(TYPES)), []
for c in charts[:n]:
    mel = torch.load(f"cache/mel/{c['sid']}.pt")
    ref = T.events_to_chart(sorted(c["events"].items()), c["bpms"])
    bpms, first = c["bpms"], c["first"]
    if use_m1:
        from pathlib import Path
        audio = next(p for p in (Path("dataset") / c["song"]).iterdir() if p.stem == "track")
        segs, first = timing.estimate(str(audio)); bpms = segs_to_bpms(segs)
    t0 = time.time()
    gen = generate(model, mel, bpms, first, c["slot"], c["level"], c["touch"], seed=0)
    txt = serialize_chart(gen)
    try:
        valid = charts_equal(parse_chart(txt), gen) is None
    except Exception:
        valid = False
    gen_texts.append(txt)
    r_on = np.array([c["first"] + g.time for g in ref.groups])
    g_on = np.array([first + g.time for g in gen.groups])
    r_b = np.array([g.beat for g in ref.groups]); g_b = np.array([g.beat for g in gen.groups])
    ng = sum(len(g.notes) for g in gen.groups); nr = sum(len(g.notes) for g in ref.groups)
    dur = max(r_on[-1] - r_on[0], 1)
    gh, rh = type_hist(gen), type_hist(ref); gen_hist += gh; ref_hist += rh
    vg, vr = check(gen, c["level"]), check(ref, c["level"])
    row = dict(song=c["song"], slot=c["slot"], level=c["level"], valid=valid, notes_gen=ng, notes_ref=nr,
               f1_50ms=f1(g_on, r_on, 0.05), f1_beat16=f1(g_b, r_b, 1 / 16) if not use_m1 else None,
               nps_gen=ng / dur, nps_ref=nr / dur, type_js=js(gh, rh),
               viol_gen=(sum(vg.values()) - vg["density"]) / max(ng, 1), viol_ref=(sum(vr.values()) - vr["density"]) / max(nr, 1),
               density_flag_gen=vg["density"] > 0, secs=time.time() - t0)
    rows.append(row)
    print(len(rows), c["song"].encode("ascii", "replace").decode()[:30], c["level"],
          {k: round(v, 3) if isinstance(v, float) else v for k, v in row.items() if k not in ("song",)}, flush=True)

# ground truth validity: SimaiSharp (AstroDX's parser) on every generated chart
import pathlib, subprocess, tempfile
from astromapper.simai import write_maidata
td = pathlib.Path(tempfile.mkdtemp())
for i, t in enumerate(gen_texts):
    (td / str(i)).mkdir(); (td / str(i) / "maidata.txt").write_text(write_maidata([("inote_5", t)]), encoding="utf-8")
ss = subprocess.run(["tools/simaicheck/bin/out/simaicheck.exe", str(td)], capture_output=True, text=True).stdout
ss_ok = [json.loads(l)["ok"] for l in ss.splitlines() if l.startswith("{")]
lv = [(level_num(r["level"]) or 0) + (0.5 if str(r["level"]).endswith("+") else 0) for r in rows]
mean = lambda k: float(np.mean([r[k] for r in rows if r[k] is not None])) if any(r[k] is not None for r in rows) else None
summ = dict(n=len(rows), timing="M1 estimated" if use_m1 else "chart tempo map", validity=mean("valid"), validity_simaisharp=float(np.mean(ss_ok)) if len(ss_ok) == len(rows) else None,
            onset_f1_50ms=mean("f1_50ms"), onset_f1_1_16_beat=mean("f1_beat16"),
            type_js_per_chart=mean("type_js"), type_js_pooled=js(gen_hist, ref_hist),
            type_share_gen=dict(zip(TYPES, (gen_hist / gen_hist[:5].sum()).round(4).tolist())),
            type_share_ref=dict(zip(TYPES, (ref_hist / ref_hist[:5].sum()).round(4).tolist())),
            density_level_spearman_gen=float(spearmanr(lv, [r["nps_gen"] for r in rows])[0]),
            density_level_spearman_ref=float(spearmanr(lv, [r["nps_ref"] for r in rows])[0]),
            nps_ratio_gen_over_ref=float(np.mean([r["nps_gen"] / max(r["nps_ref"], 1e-6) for r in rows])),
            playability_viol_per_note_gen=mean("viol_gen"), playability_viol_per_note_ref=mean("viol_ref"),
            density_flag_rate_gen=mean("density_flag_gen"), secs_per_chart=mean("secs"))
print(json.dumps(summ, indent=1))
tag = "m1" if use_m1 else "gt"
json.dump(dict(summary=summ, rows=rows), open(f"reports/m4_{tag}.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
