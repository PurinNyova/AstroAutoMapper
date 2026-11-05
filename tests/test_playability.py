from astromapper.simai import parse_chart
from astromapper.playability import check


def test_clean_chart_has_no_violations():
    assert not +check(parse_chart("(120){4}1,2,3/7,4h[4:1],5,E"), "5")


def test_hands_jack_slide_tap():
    c = check(parse_chart("(120){4}1/3/5,E"))
    assert c["hands"] == 1
    c = check(parse_chart("(120){64}1,1,E"))
    assert c["jack"] == 1
    c = check(parse_chart("(120){8}1>5[2:1],,,3,E"))   # 3 lies on the cw ring path 1->5 while it traces
    assert c["slide_tap"] == 1
