"""Fill a gap using the audio and chart context on either side of it."""
from __future__ import annotations
import math

import torch

from . import tokens as T
from .features import CTX_MAX, audio_crop
from .generate import sample_window

BAR = 4 * T.TPB
TRIES = 4   # versions a whole-song model writes before the best lead-out is kept


def prompt(events, start, end, prefix, remap=None):
    if not 0 <= start < end <= start + T.W:
        raise ValueError('Expected a nonnegative start and a gap of at most 16 beats')
    left = T.window_tokens(events, start - T.W, remap)[-CTX_MAX // 2:]
    right = T.window_tokens(events, end, remap)[:CTX_MAX // 2]
    # Reuse a time token for the last legal tick; no change to the pretrained vocabulary.
    return prefix + [T.SEP_CTX] + left + [T.SEP_CTX] + right + [T.SEP_CTX, T.T0 + end - start - 1, T.SEP_GEN]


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


def continue_gap(model, mel, bpms, first, events, start, end, prefix, touch, rng):
    """Whole-song models only know what came before. Let one continue from there a few times, and keep the version after
    which it finds the existing following notes most likely."""
    device = rng.device

    def window(ev, w0):   # the prompt these models were trained on: measure-aligned, previous window as context
        mem = model.encode(*(x[None].to(device).float() for x in map(torch.as_tensor, audio_crop(mel, bpms, first, w0))))
        context = T.window_tokens(ev, w0 - T.W)[-CTX_MAX:] if w0 else []
        return mem, prefix + [T.SEP_CTX] + context + [T.SEP_GEN] + T.window_tokens(ev, w0)

    before = {t: n for t, n in events.items() if t < start}
    after = {t: n for t, n in events.items() if t >= end}
    w0 = start - start % BAR
    if end > w0 + T.W:
        w0 = start
    e0 = end - end % BAR
    following = len(T.window_tokens(after, e0))
    mem, seq = window(before, w0)
    best = None
    for _ in range(TRIES if following else 1):
        grammar = GapGrammar(bpms, w0, end, touch)
        grammar.min_time = start - w0
        gen = sample_window(model, mem, seq, grammar, end - w0, .9, .95, rng, stop_past=True)
        if not grammar.done:
            continue
        new = T.decode_events(gen, w0)
        score = 0.
        if following:
            out_mem, out = window({**before, **dict(new), **after}, e0)
            at = len(out) - following
            out = torch.tensor([out[:model.max_len]], device=device)
            logp = model.decode(out_mem, out)[0].float().log_softmax(-1)
            score = logp[at - 1:-1].gather(1, out[0, at:, None]).sum().item()
        if best is None or score > best[0]:
            best = score, new
    return best and best[1]


@torch.no_grad()
def fill(model, mel, chart, first, slot, level, start, end, *, touch=True, seed=0):
    """Return only new groups in [start, end); never round-trip the rest through tokens."""
    check_selection(chart, start, end)
    if not math.isfinite(first) or first + T.beat_to_sec(chart.bpms, end / T.TPB) > mel.shape[1] / 100 + .01:
        raise ValueError('Selection exceeds the audio')
    if slot not in range(1, 7) or level not in T.LEVELS:
        raise ValueError('Expected slot 1–6 and a supported level')
    device = next(model.parameters()).device
    rng = torch.Generator(device=device).manual_seed(seed)
    events, prefix = T.chart_events(chart), T.prefix(slot, level, None, touch)
    if not model.inpaint:
        new = continue_gap(model, mel, chart.bpms, first, events, start, end, prefix, touch, rng)
        if new is None:
            raise ValueError('Incomplete passage; select fewer beats')
        return T.events_to_chart(new, chart.bpms).groups
    seq = prompt(events, start, end, prefix)
    crop, phase = audio_crop(mel, chart.bpms, first, start)
    mem = model.encode(crop[None].to(device).float(), torch.from_numpy(phase)[None].to(device))
    grammar = GapGrammar(chart.bpms, start, end, touch)
    gen = sample_window(model, mem, seq, grammar, end - start, .9, .95, rng)
    if not grammar.done:
        raise ValueError('Incomplete passage; select fewer beats')
    return T.events_to_chart(T.decode_events(gen, start), chart.bpms).groups
