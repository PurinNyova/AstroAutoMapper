import random

from astromapper import tokens as T
from astromapper.contrast import disrupt, tap_runs
from astromapper.simai import parse_chart


def seq_of(src):
    ev = T.chart_events(parse_chart(src))
    return T.prefix(5, "12", None, False) + [T.SEP_CTX, T.SEP_GEN] + T.window_tokens(ev, 0) + [T.EOS]


def test_disrupt_only_moves_interior_taps():
    seq = seq_of("(120){8}1,2b,3,4,5,6,7,8,1/5,E")
    keep, seen = list(seq), set()
    run = tap_runs(seq)[0]
    assert len(run) == 8
    for s in range(200):
        out, idx = disrupt(seq, random.Random(s))
        diff = [i for i in range(len(seq)) if out[i] != seq[i]]
        assert seq == keep and len(out) == len(seq) and diff
        assert set(diff) <= set(run[1:-1]) and set(diff) <= set(idx) <= set(run)
        assert idx[-1] > diff[-1]                          # exit transition is scored
        assert all(out[i] in T.BTN_IDS for i in diff)
        seen.add(tuple(out))
    assert len(seen) > 20
    assert disrupt(seq, random.Random(1)) == disrupt(seq, random.Random(1))


def test_uncertain_passages_skipped():
    assert disrupt(seq_of("(120){8}1,1,1,1/5,2,2,2,2,E"), random.Random(0)) is None      # runs too short
    assert tap_runs(seq_of("(120){8}1h[1:2],2,3,4,5,6,7,E")) == []                        # hold active
    assert tap_runs(seq_of("(120){8}1-5[1:2],2,3,4,5,6,7,E")) == []                       # slide active
    assert tap_runs(seq_of("(120){2}1,2,3,4,5,6,7,E")) == []                              # too slow


def test_truncated_window_drops_last_group():
    seq = seq_of("(120){8}1,2,3,4,5,6,7,8,E")
    assert len(tap_runs(seq[:-1])[0]) == 7
