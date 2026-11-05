"""M1: evaluate timing estimation vs corpus tempo maps. usage: m1_eval.py [n_songs]"""
import json, pathlib, random, re, sys
import numpy as np
from astromapper.simai import read_maidata, parse_chart
from astromapper import timing

n = int(sys.argv[1]) if len(sys.argv) > 1 else 100
dirs = sorted(p for p in pathlib.Path("dataset").iterdir() if (p / "maidata.txt").exists())
random.Random(0).shuffle(dirs)
rows = []
for d in dirs:
    if len(rows) >= n:
        break
    kv = dict(read_maidata(d / "maidata.txt"))
    audio = next((p for p in d.iterdir() if p.stem == "track"), None)
    key = next((k for k in ("inote_5", "inote_4", "inote_3") if kv.get(k, "").strip()), None)
    if audio is None or key is None:
        continue
    try:
        ch = parse_chart(kv[key])
        first = float(kv.get("first", "0") or 0)
    except Exception:
        continue
    if not ch.groups:
        continue
    t_end = ch.groups[-1].time
    ref = timing.chart_beat_times(ch.bpms, first, t_end)
    b, dn = timing.beats(str(audio))
    segs, est_first = timing.fit_tempo(b, dn)
    # dominant chart bpm = bpm covering the most time
    spans = [((ch.bpms[i + 1][0] if i + 1 < len(ch.bpms) else t_end) - t, bpm) for i, (t, _, bpm) in enumerate(ch.bpms)]
    ref_bpm = max(spans)[1]
    est_bpm = max(((segs[i + 1][0] if i + 1 < len(segs) else t_end) - t, bpm) for i, (t, bpm) in enumerate(segs))[1]
    r = est_bpm / ref_bpm
    bt = 0.0
    tm = []
    for i, (t, bpm) in enumerate(segs):
        tm.append((t, bt, bpm))
        if i + 1 < len(segs):
            bt += (segs[i + 1][0] - t) * bpm / 60
    est = timing.chart_beat_times(tm, est_first, t_end)
    rows.append(dict(song=d.name, ref_bpm=ref_bpm, est_bpm=est_bpm,
                     bpm_acc1=bool(abs(r - 1) < 0.02), bpm_acc2=any(bool(abs(r * m - 1) < 0.02) for m in (1, 2, .5, 3, 1 / 3)),
                     beat_f1_raw_beats=timing.beat_f1(b, ref), beat_f1_grid=timing.beat_f1(est, ref),
                     # &first / downbeat: distance from est first to the nearest chart bar line (chart beat%4==0)
                     first_err_ms=float(np.min(np.abs(ref[::4] - est_first)) * 1000),
                     first_beat_err_ms=float(np.min(np.abs(ref - est_first)) * 1000),
                     ref_changes=len(set(x[2] for x in ch.bpms)) > 1, est_changes=len(segs) > 1))
    print(len(rows), d.name.encode("ascii", "replace").decode(), f"{ref_bpm:g} {est_bpm:g} F1={rows[-1]['beat_f1_grid']:.2f}", flush=True)
summ = {k: float(np.mean([r[k] for r in rows])) for k in ("bpm_acc1", "bpm_acc2", "beat_f1_raw_beats", "beat_f1_grid")}
summ["n"] = len(rows)
summ["first_on_bar_50ms"] = float(np.mean([r["first_err_ms"] < 50 for r in rows]))
summ["first_on_beat_50ms"] = float(np.mean([r["first_beat_err_ms"] < 50 for r in rows]))
summ["n_changing"] = sum(r["ref_changes"] for r in rows)
summ["const_tempo_beat_f1_grid"] = float(np.mean([r["beat_f1_grid"] for r in rows if not r["ref_changes"]]))
summ["changing_tempo_beat_f1_grid"] = float(np.mean([r["beat_f1_grid"] for r in rows if r["ref_changes"]] or [np.nan]))
print(json.dumps(summ, indent=1))
json.dump(dict(summary=summ, rows=rows), open("reports/m1.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
