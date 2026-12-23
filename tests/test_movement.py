from astromapper.movement import assign, streams, transitions
from astromapper.simai import parse_chart

mean = lambda src: (lambda t: sum(x[1] for x in t) / len(t))(transitions(parse_chart(src))[0])


def test_harder_motion_costs_more():
    assert mean("(180){16}8,1,8,1,8,1,8,1,E") < mean("(180){16}8,4,1,5,2,6,3,7,E")
    assert mean("(120){16}8,4,1,5,2,6,3,7,E") < mean("(180){16}8,4,1,5,2,6,3,7,E")


def test_hands_alternate_or_repeat():
    hands = [m[2] for m in assign(streams(parse_chart("(180){16}8,1,8,1,8,1,8,1,E"))[0][0])]
    assert hands == [0, 1] * 3
    assert len(assign([(i * 0.3, (0,)) for i in range(5)])) >= 3    # a repeated button is supported


def test_coverage_skips_holds_and_slides():
    s, covered, rapid = streams(parse_chart("(120){8}1h[1:2],2,3,4,5,6,7,E"))
    assert s == [] and covered == 0 and rapid == 7
    s, covered, rapid = streams(parse_chart("(120){8}1/8,2,3,4,5,6,E"))
    assert len(s) == 1 and covered == rapid == 7
