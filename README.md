# AstroMapper 0.1.0 — Windows x64 editor

Download **AstroMapper-0.1.0-windows-x64.exe** from Assets. The single executable includes the editor and its inference scripts. No training code, model weights or songs are bundled.

1. Install [uv](https://docs.astral.sh/uv/) once: `winget install astral-sh.uv`. Windows also needs Microsoft Edge WebView2 Runtime.
2. Run the executable. It is unsigned, so Windows may display a warning. Allow internet access and several GB of disk space for the first Python operation.
3. Open an existing `.adx` or start a blank chart. Edit notes, compare takes, loop and splice passages, then export to AstroDX. For audio other than MP3, install ffmpeg (`winget install Gyan.FFmpeg`).
4. For AI generation or inpainting, download optional [models](https://github.com/PurinNyova/AstroAutoMapper/releases/tag/models-v1) in the app. Manual editing does not require weights.

Runtime files and downloads are stored in `%LOCALAPPDATA%\AstroMapper`. Charts are in its `out` folder. Back up this folder before deleting app data.

**License:** AGPL-3.0-only. License and third-party notices are included in the runtime. The source archives below contain the editor and inference source for this build. To rebuild on Windows with Rust, Tauri build prerequisites and uv, run `uv run --no-project python scripts/package.py --exe` at the source root.

**SHA-256**: `2053ae4a8c180d9c44202723a431a480d860f8fb2708cd284d29573ade31971d`
