from astromapper.simai import parse_chart, serialize_chart, transform
from astromapper import tokens as T

SRC = "(120){4}1b/5x,2h[4:1],3-7[8:1]*>2[4:1],A1f/Ch[4:1],4V62[4:3],{8}6pp2[4:1],1,E"


def test_roundtrip_tokens():
    ch = parse_chart(SRC)
    ev = T.chart_events(ch)
    c2 = T.events_to_chart(sorted(ev.items()), ch.bpms)
    assert T.chart_events(parse_chart(serialize_chart(c2))) == ev


def test_grammar_accepts_corpus_window():
    ev = T.chart_events(parse_chart(SRC))
    assert T.Grammar().valid(T.window_tokens(ev, 0) + [T.EOS])


def test_remap_equals_transform():
    ch = parse_chart(SRC)
    for k, m in ((3, False), (5, True)):
        a = T.window_tokens(T.chart_events(transform(ch, k, m)), 0)
        b = T.window_tokens(T.chart_events(ch), 0, T.remap_table(k, m))
        assert a == b


def test_mask_rules():
    g = T.Grammar(touch=False)
    assert T.ID["TOUCH"] not in g.allowed()
    for t in ("T_0", "HOLD", "P_1"):
        g.step(T.ID[t])
    assert T.ID["DB_0"] in g.allowed()
    g.step(T.ID["DB_2"]); g.step(T.ID["DF_0"])
    g.step(T.ID["T_24"]); g.step(T.ID["TAP"])
    assert T.ID["P_1"] not in g.allowed()          # hold still active on button 1
    g2 = T.Grammar()
    for t in ("T_0", "STAR", "P_1", "SLIDE", "S_straight"):
        g2.step(T.ID[t])
    ends = {T.VOCAB[i] for i in g2.allowed()}
    assert ends == {"P_3", "P_4", "P_5", "P_6", "P_7"}
    g2.step(T.ID["P_5"]); g2.step(T.ID["DB_0"])
    assert T.ID["DF_0"] not in g2.allowed()         # slide duration must be > 0
    g3 = T.Grammar()
    for t in ("T_0", "TAP", "P_2", "EACH", "TAP"):
        g3.step(T.ID[t])
    assert T.ID["P_2"] not in g3.allowed()          # no two notes on one button


def test_max_repeat_bars():
    from astromapper.generate import max_repeat_bars
    bar = 4 * T.TPB
    ev = {i * bar: [[1]] for i in range(6)}                  # 6 identical bars
    assert max_repeat_bars(ev) == 6
    for i, n in ((3, 2), (4, 3), (5, 4)):                    # bars 3-5 all different
        ev[i * bar] = [[n]]
    assert max_repeat_bars(ev) == 3
    assert max_repeat_bars(ev, from_bar=5) == 0              # only stretches reaching bar 5
    assert max_repeat_bars({}) == 0
