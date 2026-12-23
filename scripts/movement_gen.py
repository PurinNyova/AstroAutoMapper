"""Generate a fixed held-out panel with one checkpoint (normal one-pass sampler, chart tempo maps, no charter token).
usage: movement_gen.py <tag> <checkpoint> <val|test> [seed=0] [shard/num_shards]
Writes runs/movement_eval/<split>/<tag>/s<seed>/<sid>_<slot>.json. Finished charts are skipped, so it resumes."""
import json, pathlib, random, re, sys, time
import torch
from astromapper.generate import generate, load_model
from astromapper.movement import level_bucket
from astromapper.simai import serialize_chart

HARD, EASY = 32, 8
title = lambda c: re.sub(r"\s*[\[\(][^\]\)]*[\]\)]\s*$", "", c["song"]).strip().casefold()


def panel(charts, split):
    """32 charts at 12-14+ and 8 below 12, one per song where possible. Songs used as development examples are
    left out, and so are titles that also occur in an earlier split ("conflict" vs "conflict [DX]")."""
    order = ("train", "val", "test")
    seen = {title(c) for c in charts if order.index(c["split"]) < order.index(split)}
    dev = {p.name for p in pathlib.Path("examples").iterdir()}
    dev |= {title(c) for c in charts if c["sid"] in dev}
    seen |= dev
    pool = [c for c in charts if c["split"] == split and title(c) not in seen and c["level"].rstrip("+").isdigit()]
    random.Random(1).shuffle(pool)
    out, used = [], set()
    is_hard = lambda c: level_bucket(c["level"])[:2] in ("12", "13", "14")
    for want, k in ((True, HARD), (False, EASY)):
        cand = [c for c in pool if is_hard(c) == want]
        fresh, rest = [], []
        for c in cand:
            (rest if title(c) in used else fresh).append(c); used.add(title(c))
        out += (fresh + rest)[:k]
    return out


if __name__ == "__main__":
    tag, ckpt, split = sys.argv[1:4]
    seed = int(sys.argv[4]) if len(sys.argv) > 4 else 0
    i, n = map(int, sys.argv[5].split("/")) if len(sys.argv) > 5 else (0, 1)
    out = pathlib.Path(f"runs/movement_eval/{split}/{tag}/s{seed}"); out.mkdir(parents=True, exist_ok=True)
    model = load_model(ckpt)
    for c in panel(torch.load("cache/charts.pt", weights_only=False), split)[i::n]:
        f = out / f"{c['sid']}_{c['slot']}.json"
        if f.exists():
            continue
        t0 = time.time()
        gen = generate(model, torch.load(f"cache/mel/{c['sid']}.pt"), c["bpms"], c["first"], c["slot"], c["level"],
                       c["touch"], seed=seed)
        f.write_text(json.dumps(dict(checkpoint=ckpt, seed=seed, sid=c["sid"], slot=c["slot"], level=c["level"],
                                     secs=time.time() - t0, text=serialize_chart(gen))), encoding="utf-8")
        print(tag, seed, c["sid"], c["level"], round(time.time() - t0, 1), flush=True)
