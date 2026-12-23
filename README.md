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

### Desktop app

Needs [uv](https://docs.astral.sh/uv/), [Rust](https://rustup.rs/) (to build) and ffmpeg (for songs that are not mp3).

```powershell
cd gui
cargo build --release
.\target\release\astromapper.exe
```

Drop in a song, pick a difficulty, generate, preview the chart with audio, then export an `.adx`. The app runs
`generate.py`, so it must stay inside this folder. **Models** downloads any of the models from the
[`models-v1` release](https://github.com/PurinNyova/AstroAutoMapper/releases/tag/models-v1) and checks their hashes; the
list is `src/astromapper/models.json`. Charts are saved in `out/`. The preview draws curved slides approximately.

#### Chart editor

Open it from **Library** (new blank chart, `.adx` or folder), or with **Edit** on any chart. Writing, comparing, splicing
and exporting need no model weights. The app edits a copy in `out/`; the file you opened is never written to. Difficulties
you don't touch keep their exact text.

- **Tracks:** **Generate tracks** writes several versions at once, by seed or one per model, and stacks them under your
  chart. Other `.adx` files and folders can be tracks too. Click a track or press the up and down arrows to hear it at the
  same playback position; `V` flips back to your chart. Hover its name for the checkpoints, hashes, percentages and seed.
- **Timeline:** drag the ruler to scrub. Drag across the waveform or a take, or press `I` and `O` at the playhead to
  mark a passage. Drag either edge to trim, `Esc` to clear. Zoom with `-` / `=` or `Alt` / `Ctrl` + wheel.
- **Clips:** everything you drop stays a clip on the strip under the waveform, also after saving. Drag it to move it, or an
  edge to trim it; dragging an edge back out brings back more of the take. Clips lie on top of your chart, so moving or
  deleting one (`Delete`) brings back what is under it. The razor (`C`, or `Ctrl`+`K` at the playhead) cuts a clip in two,
  and also cuts your own chart into clips. Notes you edit inside a clip move with it.
  `Shift`+click picks several clips to move, copy (`Ctrl`+`C` / `V`) or delete together. Edges snap to other clips, then to the grid.
- **Ripple:** `Shift`+`Delete` takes the picked clips or the marked passage out and pulls everything after it earlier;
  `Ctrl`+drag on a clip's edge trims it and moves everything after it along. The song does not move, so check the timing.
- **Splicing:** the main lanes always show your chart while the ring previews the selected track. Press `Enter` to
  overwrite at the same time, or drag the marked take onto the lanes to preview and overwrite elsewhere. You can also
  drag along a take and then straight up in one gesture. Hold `Shift`
  during the drop to keep the original timing. Red warns about a cut hold or slide. Rewrites stay at their original beats.
  Each clip has the colour of the track it came from.
- **Rewriting:** pick 1–16 whole beats and let any model or B/C blend [rewrite them](docs/inpainting.md). A passage that would cut a hold or slide is never replaced;
  the app offers to grow it instead.
- **Keys:** `Q W E R T Y` pick a tool, `1`-`8` add or remove a note at the cursor (`0` is the centre touch; slides take
  start then end), arrows step by the snap, `Shift`+arrows select, `Alt`+arrows move or turn the selected notes, `B X F`
  break / EX / firework, `[ ]` snap, `L` loop, `Space` play, `Ctrl`+`Z Y C X V A S` as usual.

#### Editor-only release

Download the [Windows x64 editor](https://github.com/PurinNyova/AstroAutoMapper/releases/latest). Install uv once
(`winget install astral-sh.uv`) and launch the executable. It writes its runtime, models and charts under
`%LOCALAPPDATA%\AstroMapper`. The first Python action downloads dependencies (several GB). Use MP3 or install
ffmpeg for other audio formats. Models are optional and downloaded separately in the app.

Build with `uv run --no-project python scripts/package.py --exe` for a single executable, or omit `--exe` for a ZIP.
Both use the runtime allowlist in `scripts/package.py` and exclude training code and weights.

`--checkpoint a.pt@35,b.pt@65` gives the same weighted blends on the command line. Tests: `uv run pytest` and
`node --test gui/test/chart.test.js`.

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
    whisper_s: onset F1 0.727 vs 0.706 with known timing after excluding exact training audio duplicates,
    ~2.4x slower on the original benchmark (see [evaluation notes](reports/m4.md)).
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
Rebuild older caches with `scripts/cache_data.py` before evaluation. Byte-identical audio now stays in one
split (train takes precedence, then validation, then test). This changes the sampled charts.

## Limits

- Lossy cuts (design §4): per-segment slide timing, custom slide delays, explicit star markers, pseudo-each.
- Playability checker is heuristic (`src/astromapper/playability.py`); feel/flow is not auto-verified.
