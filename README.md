# AstroMapper

[Download models](https://github.com/PurinNyova/AstroAutoMapper/releases/tag/models-v1) · [AGPL-3.0-only](LICENSE) · [Model licensing and third-party notices](NOTICE.md)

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

### Inference

```powershell
uv run python generate.py song.mp3 --level 13 --slot master --title "Song Name" --artist "Artist" --out out/SongName
```

1. **Timing.** Without `--bpm`, Beat This! finds the beats and fits a tempo map (printed as `timing: first=... bpm=[...]`).
   Check this line. A long list of BPMs, or a value at half/double the real tempo, is a detection error and the
   notes will drift or play at the wrong speed. Fix it by passing `--bpm` (constant tempo) and `--first` (seconds of
   audio at a downbeat; defaults to 0 when `--bpm` is given alone). Try double or half the detected BPM if the
   notes feel too slow or too fast.
2. **Generation.** The model writes the chart in 16-beat windows, conditioned on `--level`, `--slot` and the audio.
   `--level` takes the in-game form (`12`, `12+`, `13`). `--seed` and `--temperature` (default 0.9) change the variation:
   a new seed gives a different chart, lower temperature gives safer, more repetitive patterns. `--no-touch`
   suppresses touch notes. `--charter` picks a style token from `src/astromapper/charters.json` (optional).
   `--max-repeat 6` resamples a window (up to 8 tries, slightly hotter each time) when it makes the chart repeat the
   same bars for more than 6 bars in a row (human charts: median 3, p99 8). Off by default.
   Weights: https://huggingface.co/Fioceen/AstroAutoMapper - `whisper-base.pt` (= `checkpoints/best.pt`),
   `whisper_l.pt`, `whisper_s.pt`.
   `--checkpoint a.pt,b.pt,c.pt` averages several models' next-token probabilities (ensemble). Base + whisper_l +
   whisper_s: onset F1 0.727 vs 0.710, playability flags 0.0019 vs 0.0030, ~2.4x slower (`reports/m4_gt_ens3.json`).
3. **Validation.** The output is re-parsed before it is written, so an invalid chart raises instead of being saved.
   The final line reports the note count and heuristic playability flags (`slide_tap`, `hands`, `jack`). Flags are
   warnings about awkward spots, not errors; try another `--seed` if there are many.
4. **Output.** `out/` gets `maidata.txt`, `track.mp3` (non-mp3 input is converted with ffmpeg) and a placeholder
   `bg.png` if none exists. `--title` defaults to the audio filename stem, so pass it.
   Do not point `--out` at the folder holding the input audio: the copy to `track.mp3` fails with `SameFileError`
   (after `maidata.txt` is already written).

Other options: `--checkpoint` (default `checkpoints/best.pt`; e.g. `runs/whisper_l/best.pt` for the optional 2x model once
trained; its size is read from the checkpoint). A CUDA GPU is used when available; CPU works but is slow.

To load the chart in AstroDX, put the song in its own folder with `maidata.txt`, `track.mp3`, `bg.jpg|png` and optionally
`pv.mp4`, zip the folder (so the folder is the zip root) and rename it `.adx`. Always play-test: only syntax
validity (SimaiSharp) is checked automatically, not feel.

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
