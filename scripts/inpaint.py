"""Read one selection request on stdin and emit replacement groups as JSON."""
import json
import sys
from dataclasses import asdict

import torch

from astromapper.features import load_audio, log_mel
from astromapper.generate import load_model
from astromapper.inpaint import fill
from astromapper.simai import parse_chart


def main(audio, chart, first, slot, level, start_tick, end_tick, touch=True, seed=0,
         checkpoint='runs/inpaint/best.pt'):
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    if ',' in checkpoint:
        raise ValueError('Select one inpainting checkpoint')
    model = load_model(checkpoint, device, inpaint=True)
    groups = fill(model, log_mel(load_audio(audio), device), parse_chart(chart), first,
                  slot, level, start_tick, end_tick, touch=touch, seed=seed)
    return {'groups': [asdict(g) for g in groups]}


if __name__ == '__main__':
    try:
        print(json.dumps(main(**json.load(sys.stdin.buffer)), allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        sys.exit(str(exc))
