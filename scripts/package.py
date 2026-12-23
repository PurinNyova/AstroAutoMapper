"""Build the editor-only Windows release. Use --exe for the single executable, or no argument for the ZIP.

Ships what the app runs and nothing else: no training code, configs, datasets or weights (the app downloads those).
"""
import json, os, pathlib, re, shutil, subprocess, sys, tempfile, zipfile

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
    subprocess.run(['cargo', 'build', '--locked', '--release'], cwd=ROOT / 'gui', check=True)
    version = json.loads((ROOT / "gui/tauri.conf.json").read_text(encoding="utf-8"))["version"]
    exe = ROOT / "gui/target/release/astromapper.exe"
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


def rust_notices():
    """Collect notices for the Windows dependency tree from the locked crate sources."""
    def cargo(*args):
        return subprocess.check_output(['cargo', *args, '--locked'], cwd=ROOT / 'gui').decode()

    tree = cargo('tree', '--prefix', 'none', '--edges', 'normal', '--format', '{p}')
    deps = {tuple(line.split()[:2]) for line in tree.splitlines()[1:]}
    metadata = json.loads(cargo('metadata', '--format-version', '1', '--filter-platform', 'x86_64-pc-windows-msvc'))
    crates = {p['name']: pathlib.Path(p['manifest_path']).parent for p in metadata['packages']}
    notices = []
    for name, version in sorted(deps):
        root = next(pathlib.Path(p['manifest_path']).parent for p in metadata['packages']
                    if p['name'] == name and 'v' + p['version'] == version)
        files = [f for f in sorted(root.iterdir()) if f.is_file() and
                 f.name.lower().startswith(('license', 'licence', 'notice', 'copying', 'copyright'))]
        # These crates omit their workspace license in the published crate.
        if not files and name in ('selectors', 'alloc-stdlib'):
            files = [crates['cssparser' if name == 'selectors' else 'alloc-no-stdlib'] / 'LICENSE']
        if not files and name.startswith('webview2-com'):
            files = [ROOT / 'gui/webview2-rs.LICENSE']
        if not files:
            raise RuntimeError(f'Missing license for {name}')
        notices.append(f'{name} {version} — https://crates.io/crates/{name}/{version[1:]}')
        notices.extend(f.read_text(encoding='utf8') for f in files)
    return '\n\n'.join(notices)


def portable():
    dist = ROOT / 'dist'
    dist.mkdir(exist_ok=True)
    notices = dist / 'THIRD-PARTY.txt'
    notices.write_text(rust_notices(), encoding='utf8')
    paths = {name: ROOT / name for name in FILES}
    paths[notices.name] = notices
    # Keep one explicit allowlist for the ZIP and single-file Windows builds.
    manifest = dist / 'runtime.rs'
    manifest.write_text('&[\n' + ''.join(f'("{name}", include_bytes!(r"{path}")),\n'
                                        for name, path in paths.items()) + ']\n', encoding='utf8')
    subprocess.run(['cargo', 'build', '--locked', '--release', '--features', 'portable'],
                   cwd=ROOT / 'gui', env=dict(os.environ, ASTROMAPPER_RUNTIME=str(manifest)), check=True)
    version = json.loads((ROOT / 'gui/tauri.conf.json').read_text(encoding='utf8'))['version']
    out = dist / f'AstroMapper-{version}-windows-x64.exe'
    shutil.copyfile(ROOT / 'gui/target/release/astromapper.exe', out)
    return out


if __name__ == "__main__":
    if '--exe' in sys.argv:
        out = portable()
    else:
        out = build()
        check(out)
    print(f"{out} ({out.stat().st_size / 1e6:.1f} MB)")
