# AstroMapper M2 design (for review)

All numbers come from `reports/m0.json`, `reports/m1.json` and `reports/design_stats.json` (`scripts/design_stats.py`), measured on 7647 parsed charts from 1934 songs.

## 1. Pipeline

```
audio ──► M1 timing (Beat This!, or user --bpm/--first) ──► tempo map + &first
audio ──► 80-bin log-mel (16 kHz, hop 160 = 10 ms) ──► encoder (+ beat-phase embedding from tempo map)
encoder ──► AR decoder, one 8-beat window at a time, prev-window tokens as context
        ──► grammar-masked tokens ──► absolute-geometry Chart ──► simai serializer ──► maidata.txt
```

Training uses each chart's own tempo map, which is exact. Inference uses the M1 output or the timing the user supplies. M1 currently gets the BPM right 83% of the time exactly and 99% allowing octave errors. Its grid beat F1 is 0.876.

## 2. Time resolution: 1/96 measure = 1/24 beat

This is the minimal per-measure grid denominator for each note (4/4, `reports/m0.json`):

| grid | notes | cumulative coverage of on-grid notes |
|---|---|---|
| 1,2,4,8,16 | 1,954,818 | 97.55% |
| +3,6,12,24 | +35,029 | 99.30% |
| +48 | +1,953 | 99.40% (**1/48 measure, the required minimum**) |
| +32, 96 | +10,928 | **99.94% (1/96 measure)** |
| +64, 192 | +1,134 | 100% |

At 1/48 measure, 1/32 notes are lost (10k notes, plus 845 at 1/96). At **1/96 measure (1/24 beat)** only 1/64 notes and 1/192 runs (0.06%) are lost. A further 66,454 notes (3.2%) fall off the 1/192 grid entirely: `{#s}` steps, odd `{N}`, and `{5}`/`{7}`. These get snapped to the nearest 1/24 beat, so the error is at most 1/48 beat, about 10 ms at 120 BPM.

Durations (holds, slide traces) use the same 1/24-beat unit. 99.1% of holds and 98.9% of slides lie on 1/48 beat. The tokenizer round-trip will report exact coverage at 1/24 beat as part of the M2 tests.

## 3. Windowing

- **Generation window: 16 beats** (4 measures; chosen in review). Measured per 8 beats: p50 = 8, p99 = 28, p99.9 = 39 notes, so ~2x per 16-beat window.
- **Audio window:** from 2 beats before the window start to 2 beats after its end. Capped at 3000 mel frames (30 s, Whisper-base positional limit). This covers 20 beats at any BPM >= 40.
- **Previous-window context:** the previous window's tokens, with times shifted to negative-time tokens. Prefix layout: `[prefix] SEP_CTX prev-tokens SEP_GEN`.
- **State across windows:** active holds and slides are carried from window to window (for the masks), and notes are not duplicated across windows. A note belongs to the window containing its start.
- **Sequence lengths:** decoder sequences are capped at 1536 tokens; previous-window context is truncated from the left to fit.
- **Beat-phase embedding:** each encoder frame gets sin/cos of beat phase and measure phase, computed from the tempo map. This tells the audio side where the grid lies, which the beat-quantized output needs. BPM changes need no tokens: time is counted in beats, and the tempo map converts beats to seconds on output.

## 4. Vocabulary (~580 tokens)

| group | tokens | n |
|---|---|---|
| special | PAD BOS EOS SEP_CTX SEP_GEN EACH | 6 |
| slot | SLOT_1..7 (Basic…Re:Master, Utage) | 7 |
| level | LV_1, LV_1+, …, LV_15 (from `&lv_N`, e.g. "13+") + LV_UNK (宴 etc.) | 30 |
| charter | top 27 `&des` values (each ≥30 charts, together 7135/7747 charts) + CHARTER_UNK | 28 |
| touch flag | TOUCH_ON / TOUCH_OFF | 2 |
| time | TIME_0..383 (1/24 beat within the 16-beat window); context tokens reuse the same ids after SEP_CTX | 384 |
| note type | TAP HOLD STAR TOUCH TOUCH_HOLD | 5 |
| position | BTN_1..8, A1..8, B1..8, C, D1..8, E1..8 (plain classification) | 41 |
| flags | BREAK EX FIREWORK | 3 |
| slide | SLIDE, SLIDE_BREAK | 2 |
| slide shape | straight ring_cw ring_ccw fold curve_cw curve_ccw edgecurve_cw edgecurve_ccw zigzag_s zigzag_z fan edgefold | 12 |
| duration | DUR_B_0..32 (beats) + DUR_F_0..23 (1/24 beat) | 57 |

**Grammar for one window.** Time is shared by every note in a group. Notes in a group are canonically ordered by (type, position) and joined by EACH, which serializes to `/`.

```
window := (TIME note (EACH note)*)* EOS
note   := TAP  BTN flag*
        | HOLD BTN flag* DUR
        | STAR BTN flag* slide+                 # star tap; each slide is a `*` branch
        | TOUCH SENSOR FIREWORK?
        | TOUCH_HOLD SENSOR FIREWORK? DUR
slide  := SLIDE SLIDE_BREAK? (SHAPE END_BTN [MID_BTN if edgefold])+ DUR    # chain = several segments
DUR    := DUR_B DUR_F
```

Geometry is **absolute**. END and MID are real buttons, and the shape token carries the absolute CW/CCW direction. The simai `< > ^ p q pp qq` characters are derived only in the serializer, exactly as M0 already does. This keeps rotation and mirror augmentation exact: rotation permutes position tokens, and mirroring also swaps cw/ccw and s/z.

**Lossy simplifications**, each counted during tokenization:

| construct | corpus count | handling |
|---|---|---|
| per-segment slide durations | 1,922 segments | merged into one total duration |
| custom slide delay `[bpm#…]` | 0.3% of slides (99.7% use the default 1 beat) | reset to the default |
| pseudo-each `` ` `` | — | treated as `/` |
| explicit `$`, `$$`, `@`, `?`, `!` star markers | 747 | dropped; the serializer infers stars |
| mines | 0 | not in vocab |
| holds/slides > 32.96 beats | < 0.1% | clipped |
| bare `h` (no duration) | — | DUR 0, re-emitted as bare `h` |

## 5. Constrained decoding (logit mask state machine)

- **TIME:** strictly greater than the previous group's time, and also after the end of the context window.
- **Type, position and flags:**
  - After a type token, only legal positions are allowed: BTN for TAP/HOLD/STAR, sensors for TOUCH/TOUCH_HOLD.
  - With TOUCH_OFF, the TOUCH and TOUCH_HOLD types are masked out.
  - FIREWORK is allowed only on touches, matching corpus usage.
- **No two notes on one button at once:** a button or sensor already used in the current group, or occupied by an active hold, is masked. Hold state carries across windows.
- **Slides reference a star on the same button:** this holds by construction, because slides are nested under the STAR note. Each segment's start is the previous segment's END.
- **Legal slide geometry:** a SHAPE → END → MID table derived from the corpus (`design_stats.json`) and cross-checked against SimaiSharp. Unit tests verify that every allowed entry serializes and re-parses identically. Examples:
  - straight: relative end 2–6;
  - fan and zigzag: 4 only;
  - fold (`v`): relative end not 0 or 4;
  - edgefold (`V`): the 8 observed (mid, end) pairs.
  - Combinations seen fewer than 10 times are masked (e.g. fold:4, curve:0).
- **Durations:** total must be greater than 0 for slides and touch holds. DUR_B_0 + DUR_F_0 is allowed only for HOLD (bare `h`).
- **Group size:** at most 4 notes in a group. Finer hand-limit rules belong to the M3 playability checker, which is a filter and a metric, not part of the mask.

## 6. Model (~45M parameters, bf16 on the RTX 3090)

| | encoder | decoder |
|---|---|---|
| **A (main)** | Whisper-base encoder, pretrained: 6 layers, d = 512, 80 mel, conv stride 2 → 20 ms frames, about 20M parameters. Its positional embedding is sliced to the window (512 positions). It is fine-tuned at 0.1× LR, with the first 2k steps frozen. | 6 layers, d = 512, 8 heads, cross-attention, RoPE self-attention, about 25M parameters |
| **B (baseline)** | from-scratch conformer: 8 layers, d = 384, conv kernel 31, same 80-mel input and 20 ms frames, about 20M parameters | same decoder |

- Both models are trained for the same number of steps (30k) on the same data. The comparison uses validation token loss and onset F1, and the better encoder continues training.
- **Conditioning prefix:** `BOS SLOT LV CHARTER TOUCH`.
  - CHARTER is replaced by UNK 20% of the time and LV 10% of the time, so generation also works without them.
  - The touch flag is ON if the chart contains any touch.
- **Training:**
  - Cross-entropy, with the loss computed only on the generated window.
  - AdamW, LR 3e-4, cosine schedule, warmup 2k, batch 64 windows.
  - Rotation (k×45°) plus mirroring on the fly, so each window has 16 variants.
  - Seeded, with checkpoint and resume, YAML config and TensorBoard.
- **Data:**
  - Mel spectrograms cached per song in `cache/` as fp16, about 4 GB.
  - Split by song using a hash of the folder name: 90/5/5.
  - About 285k windows per epoch, before augmentation.
  - Slot 7 (Utage/宴) is excluded by default (see question 3).
- **Inference:** windows are generated left to right using temperature/top-p sampling with the mask. The note list is then serialized, together with the headers (`&title`, `&artist`, `&first`, `&wholebpm`, `&lv_N`, `&des_N`, `&inote_N`).

## 7. Open questions for review

1. **Time grid.** 1/96 measure (1/24 beat; 99.94% of on-grid notes) instead of the minimum 1/48 measure (99.40%)? I recommend 1/96.
2. **Lossy simplifications.** Are the cuts in §4 acceptable?
3. **Utage (slot 7, 159 charts).** Exclude from training (recommended), or keep it behind its SLOT token?
4. **Window length.** 8 beats generated, with 2 beats of audio on each side?

## 8. Review decisions (2026-11-05)

1/96-measure grid; all lossy cuts accepted; Utage excluded; 16-beat windows; Whisper-base vs from-scratch conformer.

