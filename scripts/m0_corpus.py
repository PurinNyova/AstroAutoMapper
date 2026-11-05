"""M0: parse every chart, round-trip (parse->serialize->parse), and corpus stats -> reports/m0.json"""
import collections, json, pathlib, re, sys
from astromapper.simai import read_maidata, parse_chart, serialize_chart, charts_equal, SimaiError

root = pathlib.Path("dataset")
stats = collections.Counter(); errors = collections.Counter(); rt_fail = collections.Counter()
levels = collections.Counter(); notetypes = collections.Counter(); shapes = collections.Counter()
bpm_lo, bpm_hi, bpm_change, examples = [], [], 0, {}
grid = collections.Counter()   # finest grid (per measure) needed to hit each note start
for f in sorted(root.glob("*/maidata.txt")):
    for k, v in read_maidata(f):
        m = re.fullmatch(r"inote_(\d+)", k)
        if not m or not v.strip():
            continue
        stats["charts"] += 1
        try:
            ch = parse_chart(v)
        except (SimaiError, ValueError, IndexError) as e:
            key = re.sub(r"at \d+.*", "", str(e))[:60]
            errors[key] += 1; examples.setdefault(key, f"{f.parent.name}:{k}")
            continue
        stats["parsed"] += 1
        lv = dict(read_maidata(f)).get(f"lv_{m.group(1)}", "?")
        levels[(m.group(1), lv)] += 1
        bs = [b for _, _, b in ch.bpms]
        bpm_lo.append(min(bs)); bpm_hi.append(max(bs)); bpm_change += len(set(bs)) > 1
        for g in ch.groups:
            for n in g.notes:
                notetypes[n.kind] += 1
                notetypes["break"] += n.brk; notetypes["ex"] += n.ex; notetypes["firework"] += n.firework
                for sl in n.slides:
                    for s in sl.segments: shapes[s.shape + (":" + s.dir if s.dir else "")] += 1
                    notetypes["slide_path"] += 1; notetypes["chain"] += len(sl.segments) > 1
            if len(g.notes) > 1: notetypes["each_group"] += 1
            # beat position within measure as fraction; find min denominator in {1..192}
            if len(set(bs)) == 1:
                pos = (g.beat / 4) % 1
                for d in (1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 192):
                    if abs(pos * d - round(pos * d)) < 1e-3:
                        grid[d] += 1; break
                else:
                    grid["off"] += 1
        try:
            ch2 = parse_chart(serialize_chart(ch))
            d = charts_equal(ch, ch2)
        except Exception as e:
            d = f"reparse: {e}"
        if d is None:
            stats["roundtrip_ok"] += 1
        else:
            k2 = re.sub(r"[-\d.]+", "N", d)[:50]; rt_fail[k2] += 1; examples.setdefault("RT " + k2, f"{f.parent.name}:{k}")

rep = {
    "charts": stats["charts"], "parsed": stats["parsed"], "parse_rate": stats["parsed"] / stats["charts"],
    "roundtrip_ok": stats["roundtrip_ok"], "roundtrip_rate": stats["roundtrip_ok"] / max(1, stats["parsed"]),
    "unsupported": errors.most_common(), "roundtrip_failures": rt_fail.most_common(), "examples": examples,
    "difficulty_slot_counts": sorted(sum((collections.Counter({s: c}) for (s, _), c in levels.items()), collections.Counter()).items()),
    "level_counts": sum((collections.Counter({l: c}) for (_, l), c in levels.items()), collections.Counter()).most_common(),
    "note_types": notetypes.most_common(), "slide_shapes": shapes.most_common(),
    "bpm_min": min(bpm_lo), "bpm_max": max(bpm_hi), "share_with_bpm_changes": bpm_change / stats["parsed"],
    "beat_grid_min_denominator_per_measure": sorted(((str(k), v) for k, v in grid.items()), key=lambda x: -x[1]),
}
pathlib.Path("reports").mkdir(exist_ok=True)
json.dump(rep, open("reports/m0.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
for k in ("charts", "parsed", "parse_rate", "roundtrip_ok", "roundtrip_rate", "unsupported", "roundtrip_failures",
          "difficulty_slot_counts", "note_types", "slide_shapes", "bpm_min", "bpm_max", "share_with_bpm_changes",
          "beat_grid_min_denominator_per_measure"):
    print(k, "=", rep[k])
print("level_counts =", rep["level_counts"][:40])
