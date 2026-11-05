"""Calibrate the playability checker on the corpus: per-level 2 s density p99 and baseline violation rates."""
import collections, json, pathlib
import numpy as np
from astromapper.simai import read_maidata, parse_chart
from astromapper import playability as P

dens = collections.defaultdict(list); viol = collections.Counter(); notes = 0; charts = 0; dens_charts = 0
for p in sorted(pathlib.Path("dataset").glob("*/maidata.txt")):
    kv = dict(read_maidata(p))
    for s in range(1, 7):
        try:
            ch = parse_chart(kv.get(f"inote_{s}", ""))
        except Exception:
            continue
        if not ch.groups:
            continue
        lv = P.level_num(kv.get(f"lv_{s}"))
        ts = np.array([g.time for g in ch.groups for _ in g.notes])
        if lv:
            dens[lv].append(int(max(np.searchsorted(ts, t + 2.0) - i for i, t in enumerate(ts))))
        c = P.check(ch, kv.get(f"lv_{s}")); viol.update(c); dens_charts += c["density"] > 0
        notes += len(ts); charts += 1
cap = {lv: int(np.percentile(v, 99)) for lv, v in sorted(dens.items()) if len(v) > 20}
out = dict(density_p99_per_2s=cap, corpus_violations=dict(viol), notes=notes, charts=charts,
           per_note_rate={k: v / notes for k, v in viol.items() if k != "density"},
           density_chart_rate=dens_charts / charts)
print(json.dumps(out, indent=1))
json.dump(out, open("reports/m3.json", "w"), indent=1)
