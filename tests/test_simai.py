import pytest
from astromapper.simai import parse_chart, serialize_chart, charts_equal, transform, SimaiError, rot_pos


def rt(text):
    a = parse_chart(text)
    b = parse_chart(serialize_chart(a))
    assert charts_equal(a, b) is None, serialize_chart(a)
    return a


def test_timing_steps_and_bpm_change():
    # SimaiChartTests.CanReadTempoChangesWithDefaultSubdivisions semantics: (60) {4} -> 1 s per ','
    ch = rt("(60){4}1,(120)2,3,E")
    assert [g.time for g in ch.groups] == [0, 1, 1.5]
    assert ch.end == pytest.approx(2.0)
    assert [g.beat for g in ch.groups] == [0, 1, 2]


def test_explicit_step_seconds():
    ch = rt("(120){#0.25}1,3,5,")
    assert [g.time for g in ch.groups] == pytest.approx([0, 0.25, 0.5])


def test_hold_lengths():
    ch = rt("(120){1}2h[4:3],3h[#1.5],4h[60#4:1],5h,Ch[2:1],C1hf[2:1],")
    d = [g.notes[0].dur for g in ch.groups]
    assert d[:3] == pytest.approx([1.5, 1.5, 1.0])
    assert d[3] is None and ch.groups[3].notes[0].kind == "hold"
    assert ch.groups[4].notes[0].kind == "touch_hold" and ch.groups[5].notes[0].firework
    assert ch.groups[5].notes[0].pos == "C"


def test_slide_durations():
    ch = rt("(120){1}1-5[8:3],3-7[160#2],3-7[160#8:3],3-7[3##1.5],1-4[3##160#8:3],")
    s = [g.notes[0].slides[0] for g in ch.groups]
    assert (s[0].delay, s[0].dur) == pytest.approx((0.5, 0.75))
    assert (s[1].delay, s[1].dur) == pytest.approx((60 / 160, 2))
    assert (s[2].delay, s[2].dur) == pytest.approx((60 / 160, 240 / 160 / 8 * 3))
    assert (s[3].delay, s[3].dur) == pytest.approx((3, 1.5))
    assert (s[4].delay, s[4].dur) == pytest.approx((3, 240 / 160 / 8 * 3))


def test_ring_directions_absolute():
    ch = rt("(120){4}1>3[4:1],1<3[4:1],4>2[4:1],4<2[4:1],1^3[4:1],3^1[4:1],")
    dirs = [g.notes[0].slides[0].segments[0].dir for g in ch.groups]
    # top buttons: '>' = clockwise; bottom buttons (3..6): '>' = counter-clockwise
    assert dirs == ["cw", "ccw", "ccw", "cw", "cw", "ccw"]


def test_shapes_chain_multi_each():
    ch = rt("(120){4}1-4q7-2[1:2]b,1V35[4:1],1pp5[4:1]*qq5[4:1]*w5[4:1],1-4[2:1]q7[2:1]-2[1:1],2s6[4:1]/3z7[4:1],1`2,18,")
    g = ch.groups
    assert [s.shape for s in g[0].notes[0].slides[0].segments] == ["straight", "curve", "straight"]
    assert g[0].notes[0].slides[0].brk
    assert g[1].notes[0].slides[0].segments[0].mid == 3
    assert len(g[2].notes[0].slides) == 3
    assert [s.dur for s in g[3].notes[0].slides[0].segments] == pytest.approx([1.0, 1.0, 2.0])  # 240/120/2*1, ..., 240/120/1*1
    assert len(g[4].notes) == 2 and g[5].broken and len(g[6].notes) == 2


def test_decorations_touch_comments():
    ch = rt("(120){4}1bx$,2@-6[4:1],3?-7[4:1],B1f,E8,D4/C,||comment\n5$$,E")
    n = [x for g in ch.groups for x in g.notes]
    assert n[0].brk and n[0].ex and n[0].star == "$"
    assert n[1].star == "@" and n[2].nostar == "?"
    assert n[3].firework and n[4].pos == "E8" and n[6].pos == "C" and n[7].star == "$$"


@pytest.mark.parametrize("bad", ["(120){4}1h[1:0],", "(120){4}1-5,", "(120){4}A1-5[4:1],", "1,", "(120){4}1-[4:1],"])
def test_rejects(bad):
    with pytest.raises((SimaiError, ValueError)):
        parse_chart(bad)


def test_rotation_and_mirror():
    assert rot_pos("1", 1, False) == "2" and rot_pos("8", 1, False) == "1"
    assert rot_pos("1", 0, True) == "8" and rot_pos("D1", 0, True) == "D1" and rot_pos("D2", 0, True) == "D8"
    assert rot_pos("E3", 0, True) == "E7" and rot_pos("C", 3, True) == "C"
    ch = parse_chart("(120){4}2>4[4:1],1q4[4:1],2s6[4:1],1V35[4:1],")
    r = transform(ch, k=1)
    s = serialize_chart(r)
    # 2>4 cw from a top button -> 3?5 cw from a bottom button must flip to '<'
    assert s.startswith("(120){4}3<5[4:1],2q5[4:1],3s7[4:1],2V46[4:1]"), s
    m = serialize_chart(transform(ch, mirror=True))
    assert m.startswith("(120){4}7<5[4:1],8p5[4:1],7z3[4:1],8V64[4:1]"), m
    # 8 rotations return identity; mirror twice is identity
    assert charts_equal(transform(transform(ch, 5), 3), ch) is None
    assert charts_equal(transform(transform(ch, 0, True), 0, True), ch) is None


def test_serializer_simaisharp_layout():
    # SimaiSharp rejects {N}/(bpm) directly after a note, and reads "E" + next char as a sensor
    from astromapper.simai import parse_chart, serialize_chart, charts_equal
    import re
    src = "(120){4}1,{16}2,,3,(140){8}4,,E(160),"
    ch = parse_chart(src)
    s = serialize_chart(ch)
    assert not re.search(r"[0-9a-zA-Z\]][({]", s.replace("E", "")), s
    assert s.endswith("E")
    assert charts_equal(ch, parse_chart(s)) is None
