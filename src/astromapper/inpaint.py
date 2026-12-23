"""Fill a gap using the audio and chart context on either side of it."""
import math
import random

import torch

from . import tokens as T
from .data import CTX_MAX, SEQ_MAX, Windows, audio_crop
from .generate import sample_window


def prompt(events, start, end, prefix, remap=None):
    if not 0 <= start < end <= start + T.W:
        raise ValueError('Expected a nonnegative start and a gap of at most 16 beats')
    left = T.window_tokens(events, start - T.W, remap)[-CTX_MAX // 2:]
    right = T.window_tokens(events, end, remap)[:CTX_MAX // 2]
    # Reuse a time token for the last legal tick; no change to the pretrained vocabulary.
    return prefix + [T.SEP_CTX] + left + [T.SEP_CTX] + right + [T.SEP_CTX, T.T0 + end - start - 1, T.SEP_GEN]


class GapWindows(Windows):
    def get(self, idx):
        i, w0 = self.items[idx]
        c = self.c[i]
        rng = random if self.train else random.Random(idx)
        length = rng.choice([1, 2, 4, 8, 12, 16, rng.randint(1, 16)]) * T.TPB
        last_beat = min(T.W_BEATS - 1, (max(c['events']) - w0) // T.TPB)
        start = w0 + rng.randint(0, last_beat) * T.TPB
        end = start + length
        rm = T.remap_table(rng.randrange(8), rng.random() < 0.5) if self.train else None
        prefix = T.prefix(c['slot'], c['level'], None, c['touch'])
        head = prompt(c['events'], start, end, prefix, rm)
        gap = {t: notes for t, notes in c['events'].items() if start <= t < end}
        target = T.window_tokens(gap, start, rm) + [T.EOS]
        seq = (head + target)[:SEQ_MAX + 1]
        mask = [0] * (len(head) - 1) + [1] * (len(seq) - len(head))
        mel, phase = audio_crop(self.mels[c['sid']], c['bpms'], c['first'], start)
        return mel, phase, seq, mask


class GapGrammar(T.Grammar):
    """Constrain duration in seconds, even when tempo changes inside the selection."""

    def __init__(self, bpms, start, end, touch):
        super().__init__(touch=touch)
        self.bpms = bpms
        self.start = start
        self.stop = T.beat_to_sec(bpms, end / T.TPB)

    def mask(self):
        allowed = super().mask()
        beat = (self.start + self.t) / T.TPB
        remaining = self.stop - T.beat_to_sec(self.bpms, beat)
        ticks = math.floor(remaining * T.bpm_at_beat(self.bpms, beat) / 60 * T.TPB + 1e-6)
        if self.phase == 'type':
            if ticks <= T.TPB:  # slide delay plus at least one trace tick
                allowed[T.ID['STAR']] = False
            if ticks < 1:
                allowed[T.ID['TOUCH_HOLD']] = False
        elif self.phase in ('flags', 'after_seg', 'durF'):
            limit = ticks - (T.TPB if self.in_slide else 0)
            if self.phase == 'durF':
                allowed[T.DF0 + limit - self.db * T.TPB + 1:T.DF0 + T.TPB] = False
            else:
                allowed[T.DB0 + limit // T.TPB + 1:T.DF0] = False
        return allowed


def check_selection(chart, start, end):
    if not all(type(x) is int and x % T.TPB == 0 for x in (start, end)) or not 0 <= start < end <= start + T.W:
        raise ValueError('Select 1–16 whole beats starting on a beat')
    if not chart.bpms or any(not math.isfinite(bpm) or bpm <= 0 for _, _, bpm in chart.bpms):
        raise ValueError('Missing or invalid chart tempo')
    for tick in (start, end):
        boundary = T.beat_to_sec(chart.bpms, tick / T.TPB)
        for g in chart.groups:
            if g.time >= boundary - 1e-6:
                continue
            for n in g.notes:
                durations = [n.dur or 0, *(s.delay + s.dur for s in n.slides)]
                if g.time + max(durations) > boundary + 1e-6:
                    raise ValueError('Hold or slide crosses the selection; expand it to include the full action')


@torch.no_grad()
def fill(model, mel, chart, first, slot, level, start, end, *, touch=True, seed=0):
    """Return only new groups in [start, end); never round-trip the rest through tokens."""
    check_selection(chart, start, end)
    if not math.isfinite(first) or first + T.beat_to_sec(chart.bpms, end / T.TPB) > mel.shape[1] / 100 + .01:
        raise ValueError('Selection exceeds the audio')
    if slot not in range(1, 7) or level not in T.LEVELS:
        raise ValueError('Expected slot 1–6 and a supported level')
    device = next(model.parameters()).device
    seq = prompt(T.chart_events(chart), start, end, T.prefix(slot, level, None, touch))
    crop, phase = audio_crop(mel, chart.bpms, first, start)
    mem = model.encode(crop[None].to(device).float(), torch.from_numpy(phase)[None].to(device))
    grammar = GapGrammar(chart.bpms, start, end, touch)
    rng = torch.Generator(device=device).manual_seed(seed)
    gen = sample_window(model, mem, seq, grammar, end - start, .9, .95, rng)
    if not grammar.done:
        raise ValueError('Incomplete passage; select fewer beats')
    return T.events_to_chart(T.decode_events(gen, start), chart.bpms).groups
