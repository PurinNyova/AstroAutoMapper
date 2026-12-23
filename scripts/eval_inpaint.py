"""Does changing only the following notes affect reconstruction of held-out gaps?"""
import json
import random
from pathlib import Path

import torch
import torch.nn.functional as F

from astromapper import tokens as T
from astromapper.generate import load_model
from astromapper.data import GapWindows
from astromapper.inpaint import check_selection, fill
from astromapper.simai import Chart, charts_equal, parse_chart, serialize_chart


@torch.no_grad()
def evaluate():
    charts = [c for c in torch.load('cache/charts.pt', weights_only=False) if c['split'] == 'test']
    mels = {sid: torch.load(f'cache/mel/{sid}.pt') for sid in {c['sid'] for c in charts}}
    windows = GapWindows(charts, mels, 'test', False)
    model = load_model('runs/inpaint/best.pt', inpaint=True)
    ids = random.Random(42).sample(range(len(windows)), min(512, len(windows)))
    rotate = torch.tensor(T.remap_table(4, False))
    totals = torch.zeros(2, 3, device='cuda')
    counts = torch.zeros(3, device='cuda')
    for i in range(0, len(ids), 16):
        mel, phase, toks, lm = windows.batch(ids[i:i+16])
        right = (toks == T.SEP_CTX).cumsum(1) == 2
        changed = torch.where(right, rotate[toks], toks)
        target = toks[:, 1:]
        pos = lm & (target >= T.P0) & (target < T.P0 + 8)
        last = pos & (pos.flip(1).cumsum(1).flip(1) == 1)
        masks = torch.stack([lm, pos, last]).cuda()
        counts += masks.sum((1, 2))
        with torch.autocast('cuda', dtype=torch.bfloat16):
            mem = model.encode(mel.cuda().float(), phase.cuda())
            for j, x in enumerate([toks, changed]):
                logits = model.decode(mem, x[:, :-1].cuda())
                ce = F.cross_entropy(logits.float().transpose(1, 2), target.cuda(), reduction='none')
                totals[j] += (ce * masks).sum((1, 2))

    # Exercise free generation for each length on different songs, without editing source files.
    samples, seen = [], set()
    for idx in ids:
        ci, w = windows.items[idx]
        c = windows.c[ci]
        if not w or c['sid'] in seen:
            continue
        length = (1, 4, 8, 16)[len(samples) % 4]
        end = w + length * T.TPB
        if max(c['events']) <= end or not any(w <= t < end for t in c['events']):
            continue
        chart = T.events_to_chart(list(c['events'].items()), c['bpms'])
        try:
            check_selection(chart, w, end)
        except ValueError:
            continue
        seen.add(c['sid'])
        groups = fill(model, mels[c['sid']], chart, c['first'], c['slot'], c['level'], w, end, touch=c['touch'])
        assert all(w <= g.beat * T.TPB < end for g in groups)
        left = [g for g in chart.groups if g.beat * T.TPB < w]
        right = [g for g in chart.groups if g.beat * T.TPB >= end]
        edited = Chart(left + groups + right, chart.bpms)
        check_selection(edited, w, end)
        assert charts_equal(parse_chart(serialize_chart(edited)), edited) is None
        samples.append(dict(sid=c['sid'], slot=c['slot'], start=w, beats=length, groups=len(groups)))
        if len(samples) == 16:
            break
    return dict(windows=len(ids), metrics=['all', 'buttons', 'last_button'], counts=counts.tolist(),
                original_ce=(totals[0]/counts).tolist(), rotated_right_ce=(totals[1]/counts).tolist(), samples=samples)


if __name__ == '__main__':
    result = json.dumps(evaluate(), indent=2)
    Path('reports/inpaint.json').write_text(result + '\n', encoding='utf8')
    print(result)
