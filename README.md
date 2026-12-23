# AstroMapper model downloads (v1)

These are optional model files for AstroMapper. The editor is distributed separately. Download only the models you want. For manual installation, place the downloaded file at the indicated path relative to the app data root, renaming it as shown. Preserve any existing checkpoints you want to keep.

| Download | Use | Install path |
|---|---|---|
| `A-whisper-base.pt` | A: default whole-song generation | `checkpoints/best.pt` |
| `B-fine-tune.pt` | B: fine-tune, step 1000 | `runs/movement_ce/step_1000.pt` |
| `C-movement.pt` | C: movement experiment, step 2000 | `runs/movement_rank/step_2000.pt` |
| `inpaint.pt` | Experimental two-sided inpainting, 1–16 beats only | `runs/inpaint/best.pt` |
| `whisper-s.pt` | Whisper-small encoder | `runs/whisper_s/best.pt` |
| `whisper-l.pt` | Larger decoder | `runs/whisper_l/best.pt` |
| `conformer.pt` | Alternative Conformer encoder | `runs/conformer/best.pt` |

B/C ensembles use the B and C files together. No separate ensemble weights are needed. Use the inpainting model only with an editor that supports section replacement. These checkpoints require the compatible AstroMapper inference runtime; they are not standalone applications.

`models.json` lists exact file sizes, relative paths and SHA-256 checksums. `SHA256SUMS` is also available. GitHub's automatic source archives contain only this documentation and manifest. No training code, optimizer state, songs, or datasets are included.
