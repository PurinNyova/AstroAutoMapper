# AstroMapper

Generates an AstroDX / simai chart (`maidata.txt` + `track.mp3` + `bg.png`) from song audio at a requested difficulty.
Architecture: Beat This! timing stage -> 80-bin log-mel -> Whisper-base encoder (fine-tuned) -> autoregressive
transformer decoder over 16-beat windows, beat-quantized tokens (1/96 measure), grammar-masked decoding.
See `docs/design.md`.

## Use

```powershell
uv sync
uv run python generate.py song.mp3 --level 13+ --slot master --out out_dir/
# known timing (skips beat tracking):
uv run python generate.py song.mp3 --level 12 --slot expert --bpm 180 --first 0.12 --no-touch --out out_dir/
```

Options: `--slot easy|basic|advanced|expert|master|remaster`, `--charter NAME` (style token, see
`src/astromapper/charters.json`), `--seed`, `--temperature`, `--checkpoint` (default `checkpoints/best.pt`).
Non-mp3 input is converted with ffmpeg when available. Requires an NVIDIA GPU for reasonable speed.

## Reproduce

```powershell
uv run python scripts/m0_corpus.py          # parse / round-trip / corpus stats -> reports/m0.json
uv run python scripts/m1_eval.py 100        # timing eval -> reports/m1.json
uv run python scripts/cache_data.py         # mel + token cache -> cache/
uv run python scripts/train.py configs/whisper.yaml     # resumable, TensorBoard in runs/whisper/tb
uv run python scripts/train.py configs/conformer.yaml   # from-scratch baseline
uv run python scripts/train.py configs/whisper_l.yaml   # optional 2x decoder (97.8M params), not trained yet
uv run python scripts/m4_eval.py runs/whisper/best.pt 40 [--m1]
uv run pytest
```

Dataset layout: `dataset/<song>/{maidata.txt, track.mp3|ogg, bg.png|jpg}`.

## Limits

- Lossy cuts (design §4): per-segment slide timing, custom slide delays, explicit star markers, pseudo-each.
- Playability checker is heuristic (`src/astromapper/playability.py`); feel/flow is not auto-verified.
