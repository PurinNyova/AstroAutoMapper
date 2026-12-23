# Fine-tuning for comfortable movement: result

**Recommendation: keep `checkpoints/best.pt`.** Neither fine-tune gave a credible movement gain on validation or test.
The ranking loss did what it was built to do in training, but its generated charts use fewer different patterns.
These are automated proxies. They cannot show whether a chart is enjoyable to play.

| run | checkpoint | result |
|---|---|---|
| A, shipped | `checkpoints/best.pt` | keep |
| B, cross-entropy only | `runs/movement_ce/step_1000.pt` | no gain in the primary metric; hard-movement rate rose on the 4 charts below level 10 with enough movements to measure (+0.053 [+0.028, +0.086]) |
| C, cross-entropy + ranking | `runs/movement_rank/step_2000.pt` | no gain; pattern variety down 0.24 [0.06, 0.43], peak effort up 0.24 [0.02, 0.49] |

- **Sync:** no detectable change. Onset F1 on test is 0.685 (A), 0.687 (B), 0.684 (C).
- **One positive signal for B:** fewer sudden reversals on test (-0.016 [-0.028, -0.004]). Validation did not show it (-0.002),
  and about 15 metrics were compared without correction, so it is not treated as a gain.
- **Validity:** all 800 generated files parse, round-trip and pass SimaiSharp.

## Why the ranking loss had little to teach

- The shipped model already preferred the human sequence over the edited one in 98.6% of validation pairs.
- Only 11% of windows contain an eligible passage (29% at 12-14+, 4% below, on a training sample).
- Training raised the mean score margin from 1.80 to 2.27 (B stayed at 1.80). Ranking accuracy fell from 98.6% to 97.2% and
  position cross-entropy rose from 1.013 to 1.019. Timing cross-entropy stayed at 0.454-0.455.

## Limits

- The diagnostic is a hand-built effort model. Generated charts, including A, score *below* human charts on hard movements
  (0.030 vs 0.060), so this metric may miss what feels awkward. The Drive Your Fire example does score high (0.11).
- It covers rapid tap streams only, about 48% of rapid button notes in generated test charts. Holds and slides are skipped.
- 40 charts, two generation seeds, one training seed. Small effects would not be detected; level rows with 1-2 charts mean little.
- C2000 is compared with B1000 because the rule picked those steps. Validation also has matched steps.
- Identical audio is grouped across splits and shared titles are excluded, but re-encoded audio under another title is not detected.
- The test panel is new: only 4 of its charts were in the historical 40, which had just 6 charts at 13 and up.

## Setup

- Weights-only strict initialization, fresh AdamW. Audio encoder and phase projection frozen and in eval mode
  (99 tensors verified identical in a smoke run). Decoder LR 1e-5, warmup 100, cosine decay, batch 24, 2,000 steps, seed 0.
- B and C share windows, augmentation and per-step dropout seeds. Edits use their own RNG. No settings were changed mid-run.
- Selection rule and choice, both written before the results they apply to: `reports/movement/protocol.md`.
- Runtime on the RTX 3090: about 6 minutes training each; about 50 s per chart from the CLI, equal across checkpoints.
- Split sizes after audio grouping: 6,707 train, 463 validation, 314 test charts. No originally trained song was moved out of train.

```powershell
uv run --no-sync python scripts/cache_data.py
uv run --no-sync python scripts/train.py configs/movement_ce.yaml
uv run --no-sync python scripts/train.py configs/movement_rank.yaml
# generation: tag, checkpoint, split, seed (repeat for each candidate and for seeds 0 and 1)
uv run --no-sync python scripts/movement_gen.py B1000 runs/movement_ce/step_1000.pt test 0
uv run --no-sync python scripts/movement_eval.py val A B500 B1000 B2000 C500 C1000 C2000
uv run --no-sync python scripts/movement_eval.py test A B1000 C2000
# try a candidate by hand
uv run --no-sync python generate.py song.mp3 --level 13 --checkpoint runs/movement_ce/step_1000.pt --out out_dir
```

Raw results including each seed: `reports/movement/val.json`, `reports/movement/test.json`. Human calibration:
`reports/movement/calibration.json`. Generated charts: `runs/movement_eval/`. Training logs: `runs/movement_*/train.log`.

## Metrics

- `effort_outliers` (hard-movement rate, primary) / `speed_outliers`: share of estimated hand movements above the human
  training 95th percentile for the same level and note rate.
- `reversal_excess`: rate of sudden direction changes minus the human rate for the same level and note rate.
- `pattern_entropy`: variety of consecutive ring-step pairs; `pattern_nll`: how unusual they are compared with human charts.
- Brackets are 95% bootstrap intervals over charts, paired by chart.
## Test panel, all 40 charts (seeds 0 and 1 averaged)

| metric | A | B1000 | C2000 | human | B1000 - A | C2000 - A | C2000 - B1000 |
|---|---|---|---|---|---|---|---|
| effort_outliers | 0.0295 | 0.0349 | 0.0296 | 0.0604 | +0.0053 [-0.0034, +0.0147] | +0.0001 [-0.0064, +0.0071] | -0.0053 [-0.0144, +0.0024] |
| speed_outliers | 0.0315 | 0.0358 | 0.0335 | 0.0608 | +0.0043 [-0.0031, +0.0115] | +0.0020 [-0.0036, +0.0079] | -0.0023 [-0.0087, +0.0051] |
| reversal_excess | 0.0046 | -0.0110 | -0.0035 | 0.0094 | -0.0156 [-0.0278, -0.0036] | -0.0081 [-0.0241, +0.0083] | +0.0075 [-0.0068, +0.0227] |
| effort_p95 | 1.6843 | 1.6258 | 1.9288 | 2.7567 | -0.0585 [-0.4038, +0.2216] | +0.2445 [+0.0173, +0.4903] | +0.3030 [-0.0093, +0.6488] |
| flags_per_note | 0.0061 | 0.0057 | 0.0055 | 0.0055 | -0.0004 [-0.0030, +0.0017] | -0.0006 [-0.0032, +0.0015] | -0.0003 [-0.0016, +0.0012] |
| onset_f1 | 0.6846 | 0.6873 | 0.6840 | 1.0000 | +0.0027 [-0.0058, +0.0110] | -0.0007 [-0.0120, +0.0102] | -0.0033 [-0.0136, +0.0073] |
| note_ratio | 1.0589 | 1.0587 | 1.0723 | 1.0000 | -0.0002 [-0.0339, +0.0351] | +0.0134 [-0.0214, +0.0473] | +0.0136 [-0.0182, +0.0433] |
| type_js | 0.0362 | 0.0355 | 0.0371 | 0.0000 | -0.0007 [-0.0049, +0.0037] | +0.0009 [-0.0035, +0.0053] | +0.0016 [-0.0036, +0.0066] |
| pattern_entropy | 2.2979 | 2.2178 | 2.0641 | 2.5185 | -0.0532 [-0.2118, +0.0961] | -0.2412 [-0.4323, -0.0619] | -0.1807 [-0.3160, -0.0402] |
| pattern_nll | 2.9277 | 2.8166 | 2.7187 | 2.9856 | -0.1063 [-0.2696, +0.0384] | -0.2069 [-0.3850, -0.0387] | -0.1137 [-0.2159, -0.0088] |
| jack_share | 0.2752 | 0.2483 | 0.3012 | 0.2506 | -0.0200 [-0.0858, +0.0472] | +0.0229 [-0.0374, +0.0865] | +0.0577 [-0.0120, +0.1348] |
| trill_share | 0.2452 | 0.2584 | 0.2605 | 0.1987 | +0.0196 [-0.0239, +0.0625] | +0.0120 [-0.0319, +0.0522] | -0.0101 [-0.0507, +0.0325] |
| repeat_bars | 3.2875 | 3.2125 | 3.5750 | 2.6500 | -0.0750 [-0.6250, +0.4875] | +0.2875 [-0.3000, +0.8500] | +0.3625 [-0.0875, +0.8000] |
| density_flag | 0.0250 | 0.0375 | 0.0125 | 0.0250 | +0.0125 [+0.0000, +0.0375] | -0.0125 [-0.0375, +0.0000] | -0.0250 [-0.0625, +0.0000] |
| coverage | 0.4801 | 0.5026 | 0.4697 | 0.4079 | +0.0225 [-0.0095, +0.0541] | -0.0104 [-0.0482, +0.0300] | -0.0329 [-0.0693, +0.0013] |

## Test panel by level (paired difference)

| level | charts | pair | effort_outliers | reversal_excess | onset_f1 | pattern_entropy | flags_per_note |
|---|---|---|---|---|---|---|---|
| <10 | 7 | B1000 - A | +0.0525 [+0.0280, +0.0860] | -0.0033 [-0.0097, +0.0008] | +0.0029 [-0.0258, +0.0321] | -0.2787 [-0.6612, +0.1038] | +0.0008 [-0.0018, +0.0036] |
| <10 | 7 | C2000 - A | +0.0113 [-0.0110, +0.0376] | -0.0045 [-0.0142, +0.0011] | -0.0073 [-0.0350, +0.0215] | -0.2718 [-0.9794, +0.4607] | -0.0004 [-0.0012, +0.0000] |
| 10-11 | 1 | B1000 - A | +0.0200 [+0.0200, +0.0200] | -0.0089 [-0.0089, -0.0089] | +0.0138 [+0.0138, +0.0138] | - | +0.0148 [+0.0148, +0.0148] |
| 10-11 | 1 | C2000 - A | +0.0719 [+0.0719, +0.0719] | +0.0860 [+0.0860, +0.0860] | +0.0483 [+0.0483, +0.0483] | - | +0.0161 [+0.0161, +0.0161] |
| 12 | 2 | B1000 - A | -0.0132 [-0.0144, -0.0120] | +0.0029 [-0.0247, +0.0306] | +0.0160 [+0.0097, +0.0223] | -0.6246 [-0.7915, -0.4576] | +0.0004 [-0.0010, +0.0017] |
| 12 | 2 | C2000 - A | +0.0041 [+0.0021, +0.0061] | +0.0056 [-0.0321, +0.0434] | +0.0109 [+0.0095, +0.0124] | -0.6660 [-1.2709, -0.0612] | -0.0013 [-0.0025, +0.0000] |
| 12+ | 5 | B1000 - A | -0.0049 [-0.0279, +0.0213] | -0.0074 [-0.0402, +0.0241] | +0.0027 [-0.0144, +0.0208] | +0.2944 [-0.0160, +0.6048] | -0.0065 [-0.0208, +0.0014] |
| 12+ | 5 | C2000 - A | -0.0072 [-0.0163, +0.0019] | -0.0176 [-0.0466, +0.0162] | -0.0058 [-0.0205, +0.0107] | -0.3048 [-0.6090, -0.0302] | -0.0051 [-0.0208, +0.0040] |
| 13 | 9 | B1000 - A | -0.0051 [-0.0219, +0.0089] | -0.0212 [-0.0535, +0.0086] | -0.0091 [-0.0193, +0.0014] | -0.0736 [-0.4754, +0.2631] | -0.0000 [-0.0026, +0.0030] |
| 13 | 9 | C2000 - A | -0.0063 [-0.0195, +0.0044] | +0.0002 [-0.0379, +0.0422] | -0.0097 [-0.0382, +0.0119] | -0.2003 [-0.8273, +0.2915] | -0.0014 [-0.0035, +0.0003] |
| 13+ | 10 | B1000 - A | +0.0012 [-0.0094, +0.0123] | -0.0206 [-0.0418, +0.0006] | +0.0101 [-0.0115, +0.0279] | -0.0630 [-0.3251, +0.2011] | +0.0002 [-0.0035, +0.0037] |
| 13+ | 10 | C2000 - A | -0.0056 [-0.0166, +0.0032] | -0.0209 [-0.0487, +0.0041] | +0.0089 [-0.0138, +0.0300] | -0.1345 [-0.3426, +0.0505] | +0.0009 [-0.0030, +0.0046] |
| 14+ | 6 | B1000 - A | +0.0086 [-0.0023, +0.0204] | -0.0213 [-0.0470, +0.0022] | +0.0015 [-0.0117, +0.0120] | +0.0451 [-0.0956, +0.1923] | -0.0010 [-0.0055, +0.0033] |
| 14+ | 6 | C2000 - A | +0.0043 [-0.0043, +0.0141] | -0.0139 [-0.0506, +0.0210] | -0.0031 [-0.0269, +0.0241] | -0.2704 [-0.5126, -0.0705] | -0.0012 [-0.0065, +0.0035] |

## Validation panel (used for selection), paired difference from A

| candidate | effort_outliers | onset_f1 | note_ratio | jack_share | pattern_entropy | flags_per_note |
|---|---|---|---|---|---|---|
| B500 | -0.0029 [-0.0100, +0.0045] | -0.0021 [-0.0152, +0.0102] | +0.0075 [-0.0343, +0.0482] | +0.0417 [-0.0322, +0.1155] | -0.0048 [-0.1177, +0.0968] | -0.0024 [-0.0051, -0.0003] |
| B1000 | +0.0004 [-0.0064, +0.0076] | -0.0045 [-0.0146, +0.0065] | +0.0233 [-0.0072, +0.0531] | -0.0284 [-0.0845, +0.0244] | -0.0507 [-0.2059, +0.0686] | -0.0023 [-0.0050, -0.0003] |
| B2000 | +0.0060 [-0.0000, +0.0126] | +0.0038 [-0.0049, +0.0127] | -0.0033 [-0.0331, +0.0235] | -0.0106 [-0.0700, +0.0549] | -0.0436 [-0.2262, +0.1314] | -0.0013 [-0.0042, +0.0010] |
| C500 | -0.0040 [-0.0110, +0.0027] | -0.0019 [-0.0128, +0.0088] | +0.0070 [-0.0403, +0.0507] | -0.0282 [-0.0849, +0.0312] | -0.3067 [-0.4541, -0.1710] | -0.0004 [-0.0033, +0.0031] |
| C1000 | -0.0001 [-0.0083, +0.0096] | -0.0020 [-0.0141, +0.0096] | -0.0095 [-0.0387, +0.0187] | -0.0648 [-0.1252, -0.0045] | -0.3472 [-0.4867, -0.2181] | -0.0025 [-0.0054, -0.0002] |
| C2000 | -0.0012 [-0.0071, +0.0050] | +0.0025 [-0.0099, +0.0151] | +0.0285 [-0.0077, +0.0637] | -0.0257 [-0.0842, +0.0339] | -0.2767 [-0.4271, -0.1374] | -0.0022 [-0.0050, +0.0002] |

## Per-chart test results

Each cell is A / B1000 / C2000. "-" means fewer than 30 supported hand movements.

| song | level | onset F1 | note ratio | hard-movement rate | flags per note | pattern entropy |
|---|---|---|---|---|---|---|
| RPG | 1 | 0.797 / 0.874 / 0.768 | 0.852 / 0.844 / 0.762 | - / - / - | 0.000 / 0.000 / 0.000 | - / - / - |
| Seize The Day | 1 | 0.798 / 0.807 / 0.738 | 1.427 / 1.439 / 1.585 | - / - / - | 0.000 / 0.008 / 0.000 | - / - / - |
| Luminize | 4 | 0.713 / 0.655 / 0.656 | 0.915 / 0.796 / 1.015 | - / - / - | 0.000 / 0.000 / 0.000 | - / - / - |
| 創聖のアクエリオン | 7 | 0.691 / 0.691 / 0.687 | 0.985 / 1.153 / 1.072 | 0.009 / 0.029 / 0.022 | 0.005 / 0.000 / 0.002 | 2.511 / 1.789 / 1.531 |
| The world is all one !! | 7+ | 0.588 / 0.595 / 0.602 | 1.308 / 1.366 / 1.259 | 0.023 / 0.073 / 0.073 | 0.000 / 0.000 / 0.000 | 2.045 / 2.047 / 2.506 |
| 紅蓮の弓矢 | 7+ | 0.678 / 0.649 / 0.714 | 0.805 / 1.136 / 0.968 | 0.006 / 0.043 / 0.007 | 0.000 / 0.000 / 0.000 | 1.395 / 0.795 / 1.098 |
| じょいふる | 8 | 0.672 / 0.685 / 0.719 | 0.781 / 0.838 / 0.896 | 0.047 / 0.150 / 0.028 | 0.000 / 0.002 / 0.000 | 2.038 / 2.243 / - |
| とりあえずアナタがいなくなるまえに | 11+ | 0.691 / 0.705 / 0.740 | 0.877 / 0.974 / 1.054 | 0.000 / 0.020 / 0.072 | 0.005 / 0.020 / 0.021 | - / 1.248 / - |
| ARROW | 12 | 0.709 / 0.732 / 0.722 | 1.070 / 1.160 / 1.236 | 0.024 / 0.012 / 0.026 | 0.000 / 0.002 / 0.000 | 2.650 / 1.858 / 1.379 |
| 異世界かるてっと | 12 | 0.679 / 0.688 / 0.688 | 1.310 / 1.231 / 1.375 | 0.038 / 0.024 / 0.044 | 0.005 / 0.004 / 0.003 | 2.651 / 2.193 / 2.590 |
| BREaK! BREaK! BREaK! | 12+ | 0.698 / 0.703 / 0.672 | 1.251 / 1.175 / 1.170 | 0.049 / 0.032 / 0.051 | 0.003 / 0.004 / 0.004 | 2.129 / 2.379 / 2.026 |
| Living Universe | 12+ | 0.656 / 0.690 / 0.682 | 0.823 / 1.109 / 0.823 | 0.049 / 0.048 / 0.040 | 0.000 / 0.002 / 0.006 | 2.321 / 2.159 / 1.540 |
| 殿ッ！？ご乱心！？ | 12+ | 0.718 / 0.715 / 0.700 | 1.181 / 1.088 / 1.138 | 0.145 / 0.101 / 0.124 | 0.064 / 0.029 / 0.028 | 2.272 / 2.268 / 1.671 |
| 物凄い勢いでけーねが物凄いうた | 12+ | 0.671 / 0.644 / 0.674 | 0.914 / 0.947 / 1.053 | 0.021 / 0.062 / 0.028 | 0.000 / 0.001 / 0.002 | 1.287 / 1.976 / 1.382 |
| 電光石火 | 12+ | 0.704 / 0.708 / 0.690 | 1.227 / 1.243 / 1.209 | 0.028 / 0.025 / 0.014 | 0.002 / 0.001 / 0.004 | 1.822 / 2.520 / 1.687 |
| Night Fly | 13 | 0.601 / 0.570 / 0.624 | 1.489 / 1.247 / 1.160 | 0.050 / 0.008 / 0.000 | 0.002 / 0.002 / 0.002 | 2.710 / 1.366 / 0.318 |
| fake!fake! | 13 | 0.687 / 0.684 / 0.699 | 1.148 / 1.027 / 1.074 | 0.038 / 0.039 / 0.031 | 0.002 / 0.003 / 0.001 | 1.371 / 2.128 / 2.475 |
| ダブルラリアット | 13 | 0.718 / 0.689 / 0.609 | 1.254 / 1.104 / 1.088 | 0.014 / 0.011 / 0.015 | 0.001 / 0.001 / 0.000 | 1.504 / 1.356 / 1.400 |
| ポケットからぬりつぶせ！ | 13 | 0.710 / 0.719 / 0.706 | 1.062 / 1.038 / 1.113 | 0.020 / 0.045 / 0.035 | 0.005 / 0.007 / 0.006 | 2.649 / 2.908 / 2.544 |
| モンスターカミング | 13 | 0.642 / 0.629 / 0.658 | 1.423 / 1.388 / 1.301 | 0.008 / 0.020 / 0.020 | 0.010 / 0.004 / 0.001 | 2.311 / 2.519 / 2.398 |
| 悪魔の踊り方 | 13 | 0.702 / 0.721 / 0.702 | 1.098 / 1.139 / 1.152 | 0.011 / 0.016 / 0.016 | 0.008 / 0.003 / 0.007 | 2.712 / 2.884 / 2.698 |
| 曖昧mind | 13 | 0.676 / 0.673 / 0.703 | 0.895 / 0.852 / 1.047 | 0.063 / 0.013 / 0.040 | 0.004 / 0.001 / 0.000 | 2.277 / 2.113 / 1.785 |
| 残響散歌 | 13 | 0.736 / 0.727 / 0.720 | 1.173 / 1.291 / 1.234 | 0.037 / 0.025 / 0.024 | 0.004 / 0.004 / 0.003 | 2.127 / 1.439 / 2.067 |
| 紅星ミゼラブル～廃憶編 | 13 | 0.720 / 0.697 / 0.682 | 1.030 / 0.997 / 1.017 | 0.024 / 0.042 / 0.026 | 0.001 / 0.011 / 0.004 | 2.251 / 2.537 / 2.425 |
| Ether Strike | 13+ | 0.708 / 0.727 / 0.732 | 1.029 / 1.029 / 1.034 | 0.025 / 0.016 / 0.025 | 0.004 / 0.012 / 0.007 | 2.676 / 2.539 / 2.724 |
| VANTABLACK RAVER | 13+ | 0.712 / 0.731 / 0.708 | 0.973 / 0.990 / 0.911 | 0.022 / 0.041 / 0.032 | 0.005 / 0.008 / 0.008 | 2.577 / 2.416 / 2.609 |
| エンジェル ドリーム | 13+ | 0.756 / 0.688 / 0.689 | 1.019 / 0.902 / 0.907 | 0.045 / 0.022 / 0.033 | 0.006 / 0.011 / 0.017 | 2.216 / 1.937 / 2.236 |
| リフヴェイン | 13+ | 0.733 / 0.726 / 0.724 | 0.997 / 0.990 / 1.136 | 0.076 / 0.050 / 0.031 | 0.008 / 0.015 / 0.016 | 2.295 / 2.049 / 2.529 |
| 人マニア | 13+ | 0.642 / 0.687 / 0.684 | 0.804 / 0.860 / 0.816 | 0.013 / 0.014 / 0.013 | 0.012 / 0.005 / 0.015 | 2.388 / 2.261 / 2.440 |
| 光線チューニング | 13+ | 0.716 / 0.733 / 0.703 | 1.224 / 1.130 / 1.264 | 0.024 / 0.025 / 0.027 | 0.002 / 0.004 / 0.000 | 2.802 / 1.821 / 2.033 |
| 分解収束テイル | 13+ | 0.614 / 0.614 / 0.668 | 1.106 / 1.022 / 1.051 | 0.019 / 0.036 / 0.029 | 0.004 / 0.009 / 0.004 | 1.959 / 2.712 / 2.165 |
| 星見草 | 13+ | 0.502 / 0.551 / 0.524 | 1.223 / 1.322 / 1.295 | 0.017 / 0.049 / 0.024 | 0.009 / 0.001 / 0.004 | 2.546 / 2.807 / 2.189 |
| 白花の天使 | 13+ | 0.639 / 0.672 / 0.691 | 1.237 / 1.209 / 1.275 | 0.035 / 0.044 / 0.022 | 0.019 / 0.011 / 0.007 | 2.460 / 2.666 / 2.264 |
| 胡蝶乃舞 | 13+ | 0.702 / 0.694 / 0.690 | 0.986 / 0.920 / 0.916 | 0.029 / 0.020 / 0.012 | 0.006 / 0.003 / 0.006 | 2.489 / 2.571 / 1.874 |
| Good bye, Merry-Go-Round | 14 | 0.724 / 0.732 / 0.726 | 1.132 / 1.102 / 1.085 | 0.004 / 0.019 / 0.030 | 0.001 / 0.007 / 0.002 | 2.576 / 2.420 / 2.075 |
| INFiNiTE ENERZY -Overdoze- | 14 | 0.700 / 0.720 / 0.756 | 1.086 / 0.978 / 1.055 | 0.003 / 0.036 / 0.012 | 0.005 / 0.001 / 0.005 | 2.441 / 2.278 / 2.478 |
| 蜘蛛の糸 | 14 | 0.630 / 0.637 / 0.623 | 0.765 / 0.756 / 0.862 | 0.002 / 0.006 / 0.006 | 0.012 / 0.004 / 0.016 | 2.365 / 2.688 / 2.252 |
| Divide et impera! | 14+ | 0.674 / 0.666 / 0.649 | 0.921 / 0.984 / 0.929 | 0.040 / 0.031 / 0.027 | 0.003 / 0.005 / 0.010 | 2.786 / 3.027 / 2.653 |
| False Amber (from the Black Bazaar, Or by A Kervan Trader from the Lands Afar, Or Buried Beneath the Shifting Sands That Lead Everywhere but Nowhere) | 14+ | 0.691 / 0.699 / 0.696 | 0.903 / 1.015 / 1.029 | 0.013 / 0.030 / 0.013 | 0.011 / 0.016 / 0.006 | 2.841 / 2.908 / 2.702 |
| Re_Unknown X | 14+ | 0.590 / 0.563 / 0.541 | 0.657 / 0.560 / 0.523 | 0.020 / 0.013 / 0.020 | 0.016 / 0.009 / 0.003 | 2.273 / 2.231 / 1.499 |

## Example: Drive Your Fire, Master 12+, 10.99-12.94 s

Development example, not part of any panel. Same CLI command and seed 0. `L`/`R` is the estimated hand; groups with a hold, slide or a lone short run have none.

- **shipped example:** `6L 5R 7L 5R 4R 8L 4R 4R 8L 4R 2R 6L 4R 4R 8L 4R 2L`
- **A:** `5R 6L 4R 6L 5R 7L 6L 5R 7L 6R 8L 4R 3R 1L 2L 3R 1L`
- **B1000:** `6 7 8 6/5(hold) 7 7 8 1`
- **C2000:** `2 1 8 7 5/6(hold) 7 6 5 4L`
