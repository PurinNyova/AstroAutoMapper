import pytest
import torch

from astromapper import tokens as T
from astromapper.data import GapWindows
from astromapper.inpaint import GapGrammar, check_selection, fill, prompt
from astromapper.simai import parse_chart, serialize_chart


def test_gap_context_excludes_target_and_keeps_end():
    chart = parse_chart('(120){4}1,2,3,4,')
    events = T.chart_events(chart)
    head = prompt(events, 24, 72, [])
    assert [T.VOCAB[t] for t in head if t in T.BTN_IDS] == ['P_1', 'P_4']
    assert head[-2:] == [T.T0 + 47, T.SEP_GEN]
    assert head == prompt({0: events[0], 72: events[72]}, 24, 72, [])


def test_loss_only_on_gap_and_eos():
    chart = parse_chart('(120){4}' + '1,2,3,4,' * 10)
    c = dict(sid='x', events=T.chart_events(chart), bpms=chart.bpms, first=0,
             slot=5, level='13', touch=False, split='val')
    windows = GapWindows([c], {'x': torch.zeros(80, 2000)}, 'val', False)
    for idx in range(len(windows)):
        _, _, seq, mask = windows.get(idx)
        sep = seq.index(T.SEP_GEN)
        assert mask == [0] * sep + [1] * (len(seq) - sep - 1)
        assert seq[-1] == T.EOS
        assert all(t <= seq[sep - 1] for t in seq[sep + 1:] if T.T0 <= t < T.T0 + T.W)


@pytest.mark.parametrize('text', ['(120){4}1h[4:2],,3,', '(120){4}1-5[4:1],,3,'])
def test_reject_crossing_action(text):
    chart = parse_chart(text)
    for start, end in [(0,24), (24,48)]:
        with pytest.raises(ValueError, match='crosses'):
            check_selection(chart, start, end)
    check_selection(chart, 0, 48)


def test_duration_limits_follow_tempo_change():
    # Two beats take 0.75s, i.e. 36 ticks at the starting tempo.
    g = GapGrammar([(0,0,120), (.5,1,240)], 0, 48, True)
    for tok in [T.T0, T.ID['HOLD'], T.P0]:
        g.step(tok)
    assert g.mask()[T.DB0 + 1] and not g.mask()[T.DB0 + 2]
    g.step(T.DB0 + 1)
    assert g.mask()[T.DF0 + 12] and not g.mask()[T.DF0 + 13]
    g.step(T.DF0 + 12)
    g.step(T.T0 + 24)
    assert not g.mask()[T.ID['STAR']]


def test_replacement_only_and_exclusive_end():
    class Stub(torch.nn.Module):
        max_len = 1024
        inpaint = True
        def __init__(self):
            super().__init__()
            self.weight = torch.nn.Parameter(torch.zeros(1))

        def encode(self, mel, phase):
            return iter([T.T0, T.ID['TAP'], T.P0, T.T0 + 24])

        def decode(self, mem, x):
            logits = torch.zeros(1, 1, T.V)
            logits[..., T.EOS] = 30
            logits[..., next(mem)] = 60
            return logits

    chart = parse_chart('(120){4}2,3,4,')
    before = serialize_chart(chart)
    groups = fill(Stub(), torch.zeros(80, 200), chart, 0., 5, '13', 24, 48)
    assert [(g.beat, g.time, g.notes[0].pos) for g in groups] == [(1, .5, '1')]
    assert serialize_chart(chart) == before


def test_whole_song_model_stays_in_the_gap_and_keeps_the_best_lead_out():
    """The stub writes button 1, 2, 3 or 4 on successive tries, wants to go on past the gap, and expects 5 after a 3."""
    class Stub(torch.nn.Module):
        max_len = 1024
        inpaint = False
        def __init__(self):
            super().__init__()
            self.weight = torch.nn.Parameter(torch.zeros(1))
            self.tries = 0

        def encode(self, mel, phase):
            return None

        def decode(self, mem, x):
            seq = x[0].tolist()
            logits = torch.zeros(1, len(seq), T.V)
            gen = seq[seq.index(T.SEP_GEN) + 1:]
            if T.T0 + 72 in gen:   # scoring: the note after the gap is in the sequence
                logits[0, :, T.P0 + 4] = 9. if T.P0 + 2 in gen else 0.
                return logits
            assert gen[:3] == [T.T0, T.ID['TAP'], T.P0 + 7]   # the note before the gap, in the same bar
            step = len(gen) - 3
            self.tries += step == 0
            logits[0, -1, [T.T0 + 24, T.ID['TAP'], T.P0 + self.tries - 1, T.T0 + 80][step]] = 60
            return logits

    model, chart = Stub(), parse_chart('(120){4}8,6,6,5,')
    groups = fill(model, torch.zeros(80, 400), chart, 0., 5, '13', 24, 72)
    assert model.tries == 4
    assert [(g.beat, [n.pos for n in g.notes]) for g in groups] == [(1, ['3'])]
