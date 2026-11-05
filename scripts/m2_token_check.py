"""Corpus check for tokens.py: every window passes the grammar mask (with augmentation), and
tokens -> chart -> simai -> parse -> tokens is identical. usage: m2_token_check.py [n_charts]"""
import collections, json, pathlib, random, sys
from astromapper.simai import read_maidata, parse_chart, serialize_chart
from astromapper import tokens as T

n_max = int(sys.argv[1]) if len(sys.argv) > 1 else 10**9
st = collections.Counter(); lens = []; bad = []
files = sorted(pathlib.Path("dataset").glob("*/maidata.txt"))
for p in files:
    kv = dict(read_maidata(p))
    for slot in range(1, 7):
        if st["charts"] >= n_max:
            break
        try:
            ch = parse_chart(kv.get(f"inote_{slot}", ""))
        except Exception:
            continue
        if not ch.groups:
            continue
        st["charts"] += 1
        ev = T.chart_events(ch)
        nw = max(ev) // T.W + 1
        rm = T.remap_table(random.randrange(8), random.random() < .5)
        ok = True
        occ = {}
        for w in range(nw):
            toks = T.window_tokens(ev, w * T.W, rm)
            lens.append(len(toks))
            g = T.Grammar(touch=True, occ=occ)
            if not g.valid(toks + [T.EOS]):
                ok = False
                st["grammar_reject_windows"] += 1
                if len(bad) < 5:
                    bad.append((p.parent.name, slot, w, [T.VOCAB[t] for t in toks][:80]))
            occ = {k: v - T.W for k, v in g.occ.items() if v > T.W}
        st["grammar_ok_charts"] += ok
        # round trip through simai text
        evs = [(k, v) for k, v in sorted(ev.items())]
        c2 = T.events_to_chart(evs, ch.bpms)
        try:
            ev2 = T.chart_events(parse_chart(serialize_chart(c2)))
            st["roundtrip_ok"] += ev2 == ev
        except Exception as e:
            st["roundtrip_err"] += 1
print(json.dumps(dict(st), indent=1))
import numpy as np
print("tokens/16-beat window p50/p99/p99.9/max:", [float(np.percentile(lens, q)) for q in (50, 99, 99.9)], max(lens))
for b in bad:
    print(b)
