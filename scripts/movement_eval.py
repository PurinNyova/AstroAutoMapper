"""Compare generated panels (scripts/movement_gen.py) with each other and with the human charts. CPU only.
usage: movement_eval.py <val|test> <baseline tag> [tag ...]   -> reports/movement/<split>.json
Outlier rates are the share of hand movements above the human training p95 for the same level and note rate, so
humans score about 0.05. Differences are paired per chart (seeds averaged) with a bootstrap 95% interval."""
import bisect, json, math, pathlib, random, subprocess, sys, tempfile
from collections import Counter, defaultdict
import numpy as np
import torch
from astromapper import tokens as T
from astromapper.generate import max_repeat_bars
from astromapper.movement import RATE_EDGES, level_bucket, ring_trigrams, transitions
from astromapper.playability import check
from astromapper.simai import charts_equal, parse_chart, serialize_chart, write_maidata

OUT = pathlib.Path("reports/movement"); OUT.mkdir(parents=True, exist_ok=True)
KINDS = ["tap", "hold", "slide", "touch", "touch_hold"]
MIN_MOVES = 30      # fewer supported hand movements than this: movement metrics are reported as missing


def calibrate(charts):
    f = OUT / "calibration.json"
    if f.exists():
        return json.loads(f.read_text())
    pool = [c for c in charts if c["split"] == "train" and c["events"]]
    random.Random(0).shuffle(pool)
    per = defaultdict(list)
    for c in pool:
        per[level_bucket(c["level"])].append(c)
    cells, tri = defaultdict(list), defaultdict(Counter)
    for lv, cs in per.items():
        for c in cs[:300]:
            ch = T.events_to_chart(sorted(c["events"].items()), c["bpms"])
            tri[lv] += ring_trigrams(ch)
            for r, *x in transitions(ch)[0]:
                cells[lv, r].append(x)
    cal = {}
    for lv in per:
        for r in range(len(RATE_EDGES) + 1):
            x = cells[lv, r]
            if len(x) < 200:       # too few human movements: use every level at this note rate
                x = [y for (_, q), v in cells.items() if q == r for y in v]
            e, v, rev = map(np.array, zip(*x))
            cal[f"{lv}|{r}"] = dict(n=len(cells[lv, r]), effort=float(np.quantile(e, .95)), speed=float(np.quantile(v, .95)), rev=float(rev.mean()))
    cal["trigrams"] = {lv: {f"{a}{b}": n for (a, b), n in t.items()} for lv, t in tri.items()}
    f.write_text(json.dumps(cal, indent=1))
    return cal


def f1(est, ref, tol):
    i = j = hit = 0
    while i < len(est) and j < len(ref):
        d = est[i] - ref[j]
        if abs(d) <= tol: hit += 1; i += 1; j += 1
        elif d < 0: i += 1
        else: j += 1
    return 2 * hit / max(len(est) + len(ref), 1)


def js(p, q):
    p, q = p / max(p.sum(), 1), q / max(q.sum(), 1)
    m = np.maximum((p + q) / 2, 1e-12)
    kl = lambda a: float(np.sum(np.where(a > 0, a * np.log2(np.maximum(a, 1e-12) / m), 0)))
    return (kl(p) + kl(q)) / 2


def kinds(ch):
    c = Counter(n.kind for g in ch.groups for n in g.notes)
    return np.array([c[k] for k in KINDS], float)


def measure(ch, ref, level, cal):
    lv = level_bucket(level)
    mv, covered, rapid = transitions(ch)
    n = sum(len(g.notes) for g in ch.groups); nr = sum(len(g.notes) for g in ref.groups)
    flags = check(ch, level)
    r = dict(notes=n, note_ratio=n / nr, onset_f1=f1([g.time for g in ch.groups], [g.time for g in ref.groups], 0.05),
             type_js=js(kinds(ch), kinds(ref)), flags_per_note=(sum(flags.values()) - flags["density"]) / max(n, 1),
             density_flag=float(flags["density"] > 0), coverage=covered / max(rapid, 1), moves=len(mv),
             repeat_bars=max_repeat_bars(T.chart_events(ch)))
    if len(mv) >= MIN_MOVES:
        c = [cal[f"{lv}|{m[0]}"] for m in mv]
        r |= dict(effort_outliers=float(np.mean([m[1] > k["effort"] for m, k in zip(mv, c)])),
                  speed_outliers=float(np.mean([m[2] > k["speed"] for m, k in zip(mv, c)])),
                  reversal_excess=float(np.mean([m[3] - k["rev"] for m, k in zip(mv, c)])),
                  effort_p95=float(np.quantile([m[1] for m in mv], .95)), speed_p95=float(np.quantile([m[2] for m in mv], .95)))
    tri = ring_trigrams(ch); k = sum(tri.values())
    if k >= MIN_MOVES:
        h = cal["trigrams"][lv]; tot = sum(h.values())
        p = {t: v / k for t, v in tri.items()}
        r |= dict(pattern_nll=-sum(v * math.log((h.get(f"{a}{b}", 0) + 1) / (tot + 36)) for (a, b), v in p.items()),
                  pattern_entropy=-sum(v * math.log(v) for v in p.values()),
                  jack_share=sum(v for t, v in p.items() if 0 in t), trill_share=sum(v for (a, b), v in p.items() if a and (a + b) % 8 == 0))
    return r


def simaisharp(texts):
    td = pathlib.Path(tempfile.mkdtemp())
    for i, t in enumerate(texts):
        (td / str(i)).mkdir(); (td / str(i) / "maidata.txt").write_text(write_maidata([("inote_5", t)]), encoding="utf-8")
    o = subprocess.run(["tools/simaicheck/bin/out/simaicheck.exe", str(td)], capture_output=True, text=True).stdout
    ok = [json.loads(l)["ok"] for l in o.splitlines() if l.startswith("{")]
    return sum(ok), len(ok), len(texts)


def diff(a, b, k, keep):
    """Paired mean of b - a on metric k over charts where both have it."""
    d = np.array([b[c][k] - a[c][k] for c in keep if k in a[c] and k in b[c]])
    if not len(d):
        return None
    boot = np.random.default_rng(0).choice(d, (4000, len(d))).mean(1)
    return dict(mean=float(d.mean()), lo=float(np.quantile(boot, .025)), hi=float(np.quantile(boot, .975)), n=len(d), better_lower=int((d < 0).sum()))


if __name__ == "__main__":
    split, tags = sys.argv[1], sys.argv[2:]
    charts = {f"{c['sid']}_{c['slot']}": c for c in torch.load("cache/charts.pt", weights_only=False)}
    cal = calibrate(list(charts.values()))
    root = pathlib.Path("runs/movement_eval") / split
    data, meta = {}, {}
    for tag in tags:
        runs, texts, bad, secs = defaultdict(list), [], 0, []
        for f in sorted(root.glob(f"{tag}/s*/*.json")):
            g, c = json.loads(f.read_text(encoding="utf-8")), charts[f.stem]
            ch = parse_chart(g["text"]); texts.append(g["text"]); secs.append(g["secs"])
            bad += charts_equal(parse_chart(serialize_chart(ch)), ch) is not None
            ref = T.events_to_chart(sorted(c["events"].items()), c["bpms"])
            runs[f.stem].append(measure(ch, ref, c["level"], cal) | dict(seed=g["seed"], secs=g["secs"]))
        data[tag] = {k: {m: float(np.mean([r[m] for r in v if m in r])) for m in {m for r in v for m in r} - {"seed"}} for k, v in runs.items()}
        meta[tag] = dict(charts=len(runs), files=len(texts), roundtrip_failures=bad, simaisharp_ok=simaisharp(texts), secs_mean=float(np.mean(secs)), per_seed=runs)
    ids = sorted(set.intersection(*(set(d) for d in data.values())))
    refs = {i: T.events_to_chart(sorted(charts[i]["events"].items()), charts[i]["bpms"]) for i in ids}
    data["human"] = {i: measure(refs[i], refs[i], charts[i]["level"], cal) for i in ids}
    keys = ["onset_f1", "note_ratio", "type_js", "flags_per_note", "density_flag", "coverage", "effort_outliers", "speed_outliers",
            "reversal_excess", "effort_p95", "speed_p95", "pattern_nll", "pattern_entropy", "jack_share", "trill_share", "repeat_bars"]
    groups = {"all": ids}
    for i in ids:
        groups.setdefault(level_bucket(charts[i]["level"]), []).append(i)
    groups["12+ and up"] = [i for i in ids if level_bucket(charts[i]["level"]) in ("12+", "13", "13+", "14+")]
    res = dict(split=split, meta=meta, songs={i: [charts[i]["song"], charts[i]["level"]] for i in ids}, per_chart=data, means={}, paired={})
    for g, keep in groups.items():
        res["means"][g] = {t: {k: float(np.mean(x)) if (x := [data[t][i][k] for i in keep if k in data[t][i]]) else None for k in keys} for t in data}
        res["paired"][g] = {f"{b} - {a}": {k: diff(data[a], data[b], k, keep) for k in keys} for x, a in enumerate(tags) for b in tags[x + 1:]}
    (OUT / f"{split}.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    for g in ("all", "12+ and up"):
        print(f"\n{g} ({len(groups[g])} charts)\n" + " " * 16 + "".join(f"{t[:11]:>12}" for t in data))
        for k in keys:
            print(f"{k:16}" + "".join(f"{v:12.4f}" if (v := res["means"][g][t][k]) is not None else f"{'-':>12}" for t in data))
    print("\npaired vs", tags[0], "(all): mean [95% interval]")
    for t in tags[1:]:
        for k in keys:
            if d := res["paired"]["all"][f"{t} - {tags[0]}"][k]:
                print(f"{t:12} {k:16} {d['mean']:+.4f} [{d['lo']:+.4f}, {d['hi']:+.4f}] n={d['n']}" + (" *" if d["lo"] * d["hi"] > 0 else ""))
    print({t: {k: v for k, v in m.items() if k != "per_seed"} for t, m in meta.items()})
