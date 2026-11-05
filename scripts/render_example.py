"""Render a corpus chart (timeline + ring), plus its rotated/mirrored augmentation. usage: song_dir inote_N t0 t1"""
import sys, pathlib
from astromapper.simai import read_maidata, parse_chart, transform, serialize_chart, charts_equal
from astromapper import render

d, key, t0, t1 = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4])
out = pathlib.Path("reports/renders"); out.mkdir(parents=True, exist_ok=True)
ch = parse_chart(dict(read_maidata(pathlib.Path(d) / "maidata.txt"))[key])
render.timeline(ch, str(out / "m0_timeline.png"), t0, t1, f"{pathlib.Path(d).name} {key}")
render.ring(ch, str(out / "m0_ring.png"), t0, 1.5, "original")
aug = transform(ch, k=2, mirror=True)
re = parse_chart(serialize_chart(aug))
print("augmented re-parse equal:", charts_equal(aug, re) is None)
render.ring(re, str(out / "m3_ring_rot2_mirror.png"), t0, 1.5, "mirror + rotate 90deg (re-parsed)")
