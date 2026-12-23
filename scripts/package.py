"""Build the editor-only Windows release: dist/AstroMapper-<version>-windows.zip. Run `cargo build --release` in gui/ first.

Ships what the app runs and nothing else: no training code, configs, datasets or weights (the app downloads those).
"""
import json, pathlib, re, subprocess, sys, tempfile, zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
RUNTIME = ["download", "features", "generate", "inpaint", "model", "playability", "project", "simai", "timing", "tokens"]
FILES = ["LICENSE", "NOTICE.md", "generate.py", "pyproject.toml", "uv.lock", ".python-version",
         "scripts/gui_bridge.py", "scripts/inpaint.py",
         "src/astromapper/__init__.py", "src/astromapper/charters.json", "src/astromapper/models.json",
         *(f"src/astromapper/{m}.py" for m in RUNTIME)]
README = """AstroMapper
===========

1. Install uv, once: open a terminal and run   winget install astral-sh.uv
2. Unzip this folder somewhere you can write to, and start astromapper.exe

The first start installs Python packages (several GB), so the first action can take a while.
Models are downloaded inside the app: choose "Get models". Writing and splicing charts by hand needs none.
Songs that are not mp3 also need ffmpeg:   winget install Gyan.FFmpeg
Your charts are in the "out" folder. To update, unzip the new version over this one; charts and models stay.

https://github.com/%s
"""


def build() -> pathlib.Path:
    version = json.loads((ROOT / "gui/tauri.conf.json").read_text(encoding="utf-8"))["version"]
    exe = ROOT / "gui/target/release/astromapper.exe"
    newest = max(f.stat().st_mtime for d in ("src", "ui", "capabilities") for f in (ROOT / "gui" / d).rglob("*") if f.is_file())
    if not exe.exists() or exe.stat().st_mtime < newest:
        sys.exit("The app is missing or older than its source. Run `cargo build --release` in gui/ first.")
    out = ROOT / f"dist/AstroMapper-{version}-windows.zip"
    out.parent.mkdir(exist_ok=True)
    repo = json.loads((ROOT / "src/astromapper/models.json").read_text(encoding="utf-8"))["repo"]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(exe, "AstroMapper/astromapper.exe")
        z.writestr("AstroMapper/README.txt", README % repo)
        for f in FILES:
            z.write(ROOT / f, f"AstroMapper/{f}")
    return out


def check(out: pathlib.Path):
    """Every module must import from the package alone, so a runtime file missing from RUNTIME fails here."""
    with tempfile.TemporaryDirectory() as tmp:
        zipfile.ZipFile(out).extractall(tmp)
        src = pathlib.Path(tmp) / "AstroMapper/src"
        code = f"import sys; sys.path.insert(0, {str(src)!r})\nimport astromapper; assert astromapper.__file__.startswith({str(src)!r})\n"
        code += "\n".join(f"import astromapper.{m}" for m in RUNTIME)
        subprocess.run([sys.executable, "-c", code], cwd=tmp, check=True)
        text = "\n".join(p.read_text(encoding="utf-8") for p in src.rglob("*.py"))
        assert not re.search(r"\.backward\(|optim\.|class \w*Windows|tensorboard|wandb", text), "training code in the package"


if __name__ == "__main__":
    out = build()
    check(out)
    print(f"{out} ({out.stat().st_size / 1e6:.1f} MB)")
