"""M4: build example song folders from held-out (test-split) songs via the real CLI (M1 timing), plus
timeline renders of generated vs human chart. usage: m4_examples.py checkpoint [n=4]"""
import pathlib, random, shutil, subprocess, sys
import torch
from astromapper import render
from astromapper.simai import parse_chart, read_maidata

ckpt = sys.argv[1]
n = int(sys.argv[2]) if len(sys.argv) > 2 else 4
charts = [c for c in torch.load("cache/charts.pt", weights_only=False) if c["split"] == "test" and c["slot"] in (3, 4, 5)]
random.Random(1).shuffle(charts)
picked, songs = [], set()
for want in ("7", "10", "12", "13", "14"):   # spread of levels, one chart per song
    c = next((c for c in charts if c["level"].rstrip("+") == want and c["song"] not in songs), None)
    if c:
        picked.append(c); songs.add(c["song"])
out_root = pathlib.Path("examples"); rd = pathlib.Path("reports/renders")
slot_name = {3: "advanced", 4: "expert", 5: "master"}
for c in picked[:n]:
    src = pathlib.Path("dataset") / c["song"]
    audio = next(p for p in src.iterdir() if p.stem == "track")
    out = out_root / c["sid"]
    cmd = [sys.executable, "generate.py", str(audio), "--level", c["level"], "--slot", slot_name[c["slot"]],
           "--checkpoint", ckpt, "--title", f"{c['song']} (AstroMapper)", "--out", str(out)]
    if not c["touch"]:
        cmd.append("--no-touch")
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(c["song"].encode("ascii", "replace").decode(), c["level"], r.stdout.strip().splitlines()[-1:] or r.stderr[-800:])
    bg = next((p for p in src.iterdir() if p.stem == "bg"), None)
    if bg:   # real cover art instead of the CLI's placeholder (AstroDX reads bg.png or bg.jpg)
        (out / "bg.png").unlink(missing_ok=True); shutil.copyfile(bg, out / bg.name)
    kv = dict(read_maidata(out / "maidata.txt"))
    gen = parse_chart(kv[f"inote_{c['slot']}"])
    ref = parse_chart(dict(read_maidata(src / "maidata.txt"))[f"inote_{c['slot']}"])
    # same audio span for both; each chart's times are relative to its own &first
    a0 = c["first"] + (ref.groups[len(ref.groups) // 2].time if ref.groups else 0) - 6
    gf = float(kv.get("first", 0))
    render.timeline(gen, str(rd / f"m4_{c['sid']}_gen.png"), a0 - gf, a0 - gf + 12, f"generated  Lv{c['level']}")
    render.timeline(ref, str(rd / f"m4_{c['sid']}_ref.png"), a0 - c["first"], a0 - c["first"] + 12, f"human  Lv{c['level']}")
