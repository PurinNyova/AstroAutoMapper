# Section inpainting (experimental)

`scripts/inpaint.py` generates a candidate for a single selection. It never writes to the chart. Use a trusted local checkpoint (`runs/inpaint/best.pt` by default).

- **Inpainting checkpoint:** trained on the notes before and after the gap. It cannot generate whole songs.
- **Whole-song checkpoint, or a blend such as `a.pt@35,b.pt@65`:** trained only on what comes before. It continues from there four times, and the version after which it finds your following notes most likely is kept. The two kinds cannot be blended.

Run `uv run --no-sync python scripts/inpaint.py` at the repo root. Send a single UTF-8 JSON object on stdin, then close stdin. Example:

```json
{
  "audio": "runs/onegai/src/Onegai Doctor/track.mp3",
  "chart": "(174){4}1,2,3,4,5,6,7,8,",
  "first": 0.9911, "slot": 5, "level": "13+",
  "start_tick": 48, "end_tick": 144,
  "touch": true, "seed": 0, "checkpoint": "runs/inpaint/best.pt"
}
```

Use the current slot's full Simai text, including tempo changes. `first` is seconds from audio start to beat zero. Selections are `[start_tick, end_tick)` with **24 ticks per quarter note**, starting on a whole beat and spanning 1–16 whole beats. The final three fields are optional. Hold and slide actions must fit on one side of each boundary. Expand the selection if an existing action crosses it.

Success returns `{"groups":[...]}` on stdout. Each group matches `astromapper.simai.Group` serialized as a dataclass: `time` in chart seconds **excluding** `first`, `beat` from chart start, `bpm`, `notes`, `broken`. Only replacement groups are returned. An empty passage is possible. Keep the original until accepted, including on nonzero exit (diagnostics on stderr). The candidate can change the rhythm inside the selection.

## Reproduction

With the existing cache and `checkpoints/best.pt`, run:

```powershell
uv run --no-sync python scripts/train.py configs/inpaint.yaml
uv run --no-sync python scripts/eval_inpaint.py
```

The decoder learns to reconstruct a random hidden passage. It sees up to 192 tokens per side from adjacent 16-beat windows, the selection length, slot, level, touch setting, and the usual 20-second audio crop. Only hidden tokens and EOS contribute to loss. Audio encoder and phase projection are frozen. The evaluator rotates only the following context by four buttons, leaving the target, earlier notes and audio fixed. It also checks sampled insertions for chart round-trip and boundary safety. These checks do not measure player comfort.
