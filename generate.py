"""AstroMapper CLI.
python generate.py song.mp3 --level 13+ --slot master [--bpm 180 --first 0.12] [--no-touch] --out out_dir/
"""
import argparse, pathlib, shutil, sys
import torch

sys.path.insert(0, str(pathlib.Path(__file__).parent / "src"))
from astromapper import timing
from astromapper.features import load_audio, log_mel
from astromapper.generate import SLOTS, generate, load_model, segs_to_bpms
from astromapper.playability import check
from astromapper.simai import parse_chart, serialize_chart, write_maidata

ap = argparse.ArgumentParser()
ap.add_argument("audio")
ap.add_argument("--level", required=True, help="e.g. 12, 12+, 13")
ap.add_argument("--slot", default="master", choices=list(SLOTS))
ap.add_argument("--bpm", type=float, help="constant BPM (skips beat tracking)")
ap.add_argument("--first", type=float, help="seconds of audio at chart beat 0 (a downbeat)")
ap.add_argument("--no-touch", action="store_true")
ap.add_argument("--charter", default=None, help="optional charter (&des) style token")
ap.add_argument("--title", default=None)
ap.add_argument("--artist", default="")
ap.add_argument("--checkpoint", default="checkpoints/best.pt")
ap.add_argument("--seed", type=int, default=0)
ap.add_argument("--temperature", type=float, default=0.9)
ap.add_argument("--max-repeat", type=int, default=0,
                help="resample windows that repeat the same bars for more than N bars (human p99: 8). 0 = off")
ap.add_argument("--out", required=True)
a = ap.parse_args()

dev = "cuda" if torch.cuda.is_available() else "cpu"
audio = pathlib.Path(a.audio)
if a.bpm:
    if a.bpm != round(a.bpm):
        print(f"warning: --bpm {a.bpm:g} is not whole; rounded to {round(a.bpm)}")
    segs, first = [(0.0, float(round(a.bpm)))], a.first or 0.0
else:
    segs, first = timing.estimate(str(audio))
    if a.first is not None:
        first = a.first
bpms = segs_to_bpms(segs)
print(f"timing: first={first:.3f}s bpm={[s[1] for s in segs]}")

mel = log_mel(load_audio(audio), dev)
model = load_model(a.checkpoint, dev)
ch = generate(model, mel, bpms, first, SLOTS[a.slot], a.level, not a.no_touch, a.charter,
              temperature=a.temperature, seed=a.seed, device=dev, max_repeat=a.max_repeat)
text = serialize_chart(ch)
parse_chart(text)  # must re-parse; raises on invalid output
slot = SLOTS[a.slot]
out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
title = a.title or audio.stem
(out / "maidata.txt").write_text(write_maidata([
    ("title", title), ("artist", a.artist), ("wholebpm", f"{segs[0][1]:g}"), ("first", f"{first:.4f}"),
    (f"lv_{slot}", a.level), (f"des_{slot}", "AstroMapper"), (f"inote_{slot}", text)]), encoding="utf-8")
if audio.suffix.lower() == ".mp3":
    shutil.copyfile(audio, out / "track.mp3")
else:  # AstroDX expects track.mp3
    import subprocess
    if shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(audio), str(out / "track.mp3")], check=True)
    else:
        shutil.copyfile(audio, out / f"track{audio.suffix}")
        print(f"warning: no ffmpeg; copied as track{audio.suffix}, convert to track.mp3 for AstroDX")
if not (out / "bg.png").exists():
    from PIL import Image
    Image.new("RGB", (1080, 1080), (24, 26, 40)).save(out / "bg.png")
n = sum(len(g.notes) for g in ch.groups)
print(f"wrote {out}: {n} notes, playability {dict(check(ch, a.level))}")
