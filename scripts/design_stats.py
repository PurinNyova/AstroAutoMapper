"""Stats that feed docs/design.md: legal slide (shape, rel-end) table, touch-hold positions, notes per 8-beat
window, hold/slide durations in beats, rare flags. Writes reports/design_stats.json."""
import collections, json, pathlib
import numpy as np
from astromapper.simai import read_maidata, parse_chart

rel = collections.Counter(); th = collections.Counter(); flags = collections.Counter()
per_win, hold_b, slide_b, delay_b, segs_n = [], [], [], [], collections.Counter()
for p in sorted(pathlib.Path("dataset").glob("*/maidata.txt")):
    kv = dict(read_maidata(p))
    for i in range(1, 7):
        try:
            ch = parse_chart(kv.get(f"inote_{i}", ""))
        except Exception:
            continue
        if not ch.groups:
            continue
        w = collections.Counter()
        for g in ch.groups:
            spb = 60 / g.bpm
            w[int(g.beat // 8)] += len(g.notes)
            for n in g.notes:
                flags["mine"] += n.mine; flags["nostar"] += bool(n.nostar); flags["star"] += bool(n.star)
                if n.kind == "touch_hold":
                    th[n.pos] += 1
                if n.kind == "hold" and n.dur:
                    hold_b.append(n.dur / spb)
                if n.pos.isdigit():
                    for s in n.slides:
                        slide_b.append(s.dur / spb); delay_b.append(s.delay / spb); segs_n[len(s.segments)] += 1
                        a = int(n.pos)
                        for sg in s.segments:
                            rel[f"{sg.shape}{sg.dir}:{(sg.end - a) % 8}" + (f"/{(sg.mid - a) % 8}" if sg.mid else "")] += 1
                            flags["seg_dur"] += sg.dur is not None
                            a = sg.end
        per_win += list(w.values())


def q(x, ps=(50, 90, 99, 99.9)):
    return {p: round(float(np.percentile(x, p)), 3) for p in ps}


h = np.array(hold_b); sb = np.array(slide_b); db = np.array(delay_b)
on48 = lambda x: float(np.mean(np.abs(x * 48 - np.round(x * 48)) < 1e-3))
out = dict(slide_rel_end=dict(rel.most_common()), touch_hold_pos=dict(th), flags=dict(flags),
           notes_per_8beat_window=q(per_win), hold_beats=q(h), slide_beats=q(sb), slide_delay_beats=q(db),
           hold_on_1_48_beat=on48(h), slide_on_1_48_beat=on48(sb), delay_is_1_beat=float(np.mean(np.abs(db - 1) < 1e-3)),
           segments_per_slide=dict(segs_n))
json.dump(out, open("reports/design_stats.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
print(json.dumps({k: v for k, v in out.items() if k != "slide_rel_end"}, indent=1, ensure_ascii=False))
print(len(rel), "shape:relend combos;", list(rel.items())[:0])
print(sorted(rel.items()))
