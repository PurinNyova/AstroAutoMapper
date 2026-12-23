"""Build cache/: per-song mel (fp16 .pt) and cache/charts.pt (events, tempo map, conditioning, split).
Utage (slot 7) excluded. Folder-based splits grouped by identical audio."""
import hashlib, pathlib, sys
import torch
from astromapper.simai import read_maidata, parse_chart
from astromapper import tokens as T
from astromapper.data import group_audio_splits
from astromapper.features import load_audio, log_mel

out = pathlib.Path("cache"); (out / "mel").mkdir(parents=True, exist_ok=True)
charts, skipped = [], 0
audio_paths = {}
dirs = sorted(p for p in pathlib.Path("dataset").iterdir() if (p / "maidata.txt").exists())
for i, d in enumerate(dirs):
    audio = next((p for p in d.iterdir() if p.stem == "track"), None)
    if audio is None:
        continue
    kv = dict(read_maidata(d / "maidata.txt"))
    h = int(hashlib.md5(d.name.encode()).hexdigest(), 16) % 20
    split = "test" if h == 0 else "val" if h == 1 else "train"
    sid = hashlib.md5(d.name.encode()).hexdigest()[:12]
    first = float(kv.get("first", "0") or 0)
    found = False
    for slot in range(1, 7):
        try:
            ch = parse_chart(kv.get(f"inote_{slot}", ""))
        except Exception:
            skipped += 1
            continue
        if not ch.groups:
            continue
        found = True
        touch = any(not n.pos.isdigit() for g in ch.groups for n in g.notes)
        charts.append(dict(song=d.name, sid=sid, split=split, slot=slot, level=kv.get(f"lv_{slot}", ""),
                           des=kv.get(f"des_{slot}") or kv.get("des", ""), touch=touch, first=first,
                           bpms=ch.bpms, events=T.chart_events(ch)))
    if found:
        audio_paths[sid] = audio
    mp = out / "mel" / f"{sid}.pt"
    if found and not mp.exists():
        try:
            torch.save(log_mel(load_audio(audio)), mp)
        except Exception as e:
            print("audio fail", d.name.encode("ascii", "replace"), e)
    if i % 100 == 0:
        print(i, len(charts), flush=True)
group_audio_splits(charts, audio_paths)
torch.save(charts, out / "charts.pt")
print("charts", len(charts), "skipped", skipped, {s: sum(c["split"] == s for c in charts) for s in ("train", "val", "test")})
