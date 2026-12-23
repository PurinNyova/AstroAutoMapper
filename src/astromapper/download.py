"""Model downloads from this project's GitHub release. models.json is the catalogue: names, install paths and hashes."""
import hashlib
import json
import pathlib
import urllib.error
import urllib.request

CATALOG = json.loads((pathlib.Path(__file__).parent / "models.json").read_text(encoding="utf-8"))
BASE = f"https://github.com/{CATALOG['repo']}/releases/download/{CATALOG['tag']}"


def fetch(model: dict, base: str = BASE, progress=lambda done: None):
    """Install one model. The file appears under its final name only after its hash matches; existing files are kept."""
    dest = pathlib.Path(model["path"])
    if dest.exists():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    digest, done = hashlib.sha256(), 0
    try:
        with urllib.request.urlopen(f"{base}/{model['asset']}", timeout=60) as r, part.open("wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                progress(done)
        if digest.hexdigest() != model["sha256"]:
            raise ValueError(f"{model['name']} arrived damaged or incomplete, so it was not installed. Try again.")
        part.replace(dest)
    except urllib.error.HTTPError as e:
        raise ValueError(f"GitHub could not provide {model['name']} (error {e.code}).") from e
    except urllib.error.URLError as e:
        raise ValueError(f"Could not reach GitHub: {e.reason}") from e
    finally:
        part.unlink(missing_ok=True)


def download(paths: list[str]):
    models = [m for m in CATALOG["models"] if m["path"] in paths and not pathlib.Path(m["path"]).exists()]
    total, before, shown = sum(m["bytes"] for m in models), 0, -1

    def progress(done):
        nonlocal shown
        percent = min(100, 100 * (before + done) // total)
        if percent != shown:
            shown = percent
            print(f"{percent}%|", flush=True)

    for m in models:
        print(f"Downloading {m['name']}", flush=True)
        fetch(m, progress=progress)
        before += m["bytes"]
    return {}
