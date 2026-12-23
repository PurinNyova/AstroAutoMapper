"""Song folders for the chart editor: import, read, save and pack. Needs no model weights.

A project is a folder in out/ holding the usual maidata.txt + track + cover + video, and editor.json with the takes to
compare against. Opening anything else copies it into a new project first, so originals are never written to.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import zipfile
from dataclasses import asdict

from .playability import check
from .simai import Chart, Group, Note, Segment, Slide, charts_equal, parse_chart, read_maidata, serialize_chart, write_maidata

OUT = pathlib.Path("out")
SIDECARS = {"editor.json", "recipe.json"}
A, B, C = "checkpoints/best.pt", "runs/movement_ce/step_1000.pt", "runs/movement_rank/step_2000.pt"
LABELS = {"A shipped": ("A · Shipped", [(A, 100)]), "B fine-tune": ("B · Fine-tune", [(B, 100)]),
          "C movement": ("C · Movement", [(C, 100)])}


# ---------------------------------------------------------------- charts as JSON
def chart_json(text: str) -> dict:
    ch = parse_chart(text)
    return {"text": text, "bpms": ch.bpms, "end": ch.end, "groups": [asdict(g) for g in ch.groups]}


def chart_from(d: dict) -> Chart:
    groups = [Group(g["time"], g["beat"], g["bpm"], [
        Note(**{**n, "slides": [Slide(**{**s, "segments": [Segment(**x) for x in s["segments"]]}) for s in n["slides"]]})
        for n in g["notes"]], g["broken"]) for g in d["groups"]]
    last = max((g.time for g in groups), default=0)
    end = d.get("end")
    return Chart(groups, [tuple(b) for b in d["bpms"]], end if end is not None and end > last + 1e-3 else None)


def chart_text(d: dict) -> str:
    """Serialize, and refuse to return text that does not read back as the same chart."""
    ch = chart_from(d)
    text = serialize_chart(ch)
    diff = charts_equal(ch, parse_chart(text))
    if diff:
        raise ValueError(f"This chart cannot be written exactly ({diff})")
    return text


# ---------------------------------------------------------------- reading songs
def songs(path: pathlib.Path) -> list:
    """Song folders inside a folder or .adx, as pathlib-like objects."""
    if path.is_dir():
        found = [path] if (path / "maidata.txt").is_file() else [p.parent for p in sorted(path.glob("*/maidata.txt"))]
    else:
        z = zipfile.ZipFile(path)
        found = [zipfile.Path(z, n[:-len("maidata.txt")]) for n in z.namelist() if n.split("/")[-1] == "maidata.txt"]
    if not found:
        raise ValueError(f"No maidata.txt in {path.name}")
    return found


def song_name(song, path: pathlib.Path) -> str:
    return song.name if isinstance(song, pathlib.Path) or song.at else path.stem


def pick(path: pathlib.Path, song: str | None):
    """The chosen song, or the list of names when the caller has to choose."""
    found = {song_name(s, path): s for s in songs(path)}
    if song is None and len(found) > 1:
        return None, sorted(found)
    name = song if song is not None else next(iter(found))
    return found[name], name


def copy_song(song, dest: pathlib.Path):
    dest.mkdir(parents=True)
    for f in song.iterdir():
        # a zip entry called "C:x" would escape dest on Windows
        if f.is_file() and pathlib.PureWindowsPath(f.name).name == f.name:
            with f.open("rb") as i, (dest / f.name).open("wb") as o:
                shutil.copyfileobj(i, o)
    data = dest / "maidata.txt"
    raw = data.read_bytes()
    try:
        raw.decode("utf-8-sig")
    except UnicodeDecodeError:   # old charts are often Shift-JIS
        data.write_text(raw.decode("cp932"), encoding="utf-8")


def track(d):
    return next((f for f in sorted(d.iterdir(), key=lambda f: f.name) if f.name.lower().startswith("track.")), None)


def sha(f) -> str:
    with f.open("rb") as h:
        return hashlib.file_digest(h, "sha256").hexdigest()[:12]


def slots(meta: dict) -> dict[int, str]:
    return {int(k[6:]): v for k, v in sorted(meta.items()) if re.fullmatch(r"inote_\d+", k) and v.strip()}


def recipe_for(name: str) -> tuple[str, dict | None]:
    """The Onegai Doctor comparison files carry their recipe in the folder name only."""
    tag = re.search(r"\[([^\]]+)\]$", name)
    label = tag[1] if tag else ""
    mix = re.fullmatch(r"\w ensemble B(\d+) C(\d+)", label)
    title, models = (f"Blend · B {mix[1]} / C {mix[2]}", [(B, int(mix[1])), (C, int(mix[2]))]) if mix else LABELS.get(label, (name, None))
    return title, models and {"models": [{"path": p, "weight": w} for p, w in models], "seed": 0, "from": f"file label “{label}”"}


def as_take(d: pathlib.Path, name: str) -> dict:
    meta = dict(read_maidata(d / "maidata.txt"))
    title, recipe = recipe_for(name)
    if (d / "recipe.json").exists():
        recipe = json.loads((d / "recipe.json").read_text(encoding="utf-8"))
    t = track(d)
    return {"name": title, "recipe": recipe, "first": float(meta.get("first") or 0), "audio": t and sha(t),
            "charts": {str(s): {"level": meta.get(f"lv_{s}", ""), "text": v} for s, v in slots(meta).items()}}


def parsed(take: dict) -> dict:
    charts = {}
    for s, c in take["charts"].items():
        try:
            charts[s] = {**c, **chart_json(c["text"])}
        except ValueError as e:
            charts[s] = {**c, "error": str(e)}
    return {**take, "charts": charts}


def read(folder: str) -> dict:
    d = OUT / folder
    meta = dict(read_maidata(d / "maidata.txt"))
    song = {"charts": {str(s): {"level": meta.get(f"lv_{s}", ""), "des": meta.get(f"des_{s}", ""), "text": v}
                       for s, v in slots(meta).items()}}
    song = parsed(song)
    for c in song["charts"].values():
        if "error" not in c:
            c["flags"] = dict(check(parse_chart(c["text"]), c["level"]))
    side = json.loads((d / "editor.json").read_text(encoding="utf-8")) if (d / "editor.json").exists() else {}
    t = track(d)
    # clips describe the chart as it was saved, so they only count while its text is still the same
    saved = side.get("layers", {})
    layers = {s: x for s, x in saved.items() if song["charts"].get(s, {}).get("text", "").split() == x["text"].split()}
    return {**song, "layers": layers, "detached": len(layers) < len(saved), "folder": folder, "title": meta.get("title", folder), "artist": meta.get("artist", ""),
            "first": float(meta.get("first") or 0), "audio": t and str(t.resolve()), "audioId": t and sha(t),
            "project": bool(side), "takes": [parsed(x) for x in side.get("takes", [])], "history": side.get("history", [])}


# ---------------------------------------------------------------- creating and saving projects
def fresh(name: str) -> pathlib.Path:
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)[:90].strip().strip(".") or "chart"
    d, n = OUT / base, 2
    while d.exists():
        d, n = OUT / f"{base} {n}", n + 1
    return d


def write_atomic(path: pathlib.Path, text: str):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_side(d: pathlib.Path, side: dict):
    write_atomic(d / "editor.json", json.dumps(side, ensure_ascii=False))


def open_song(path: str, song: str | None = None) -> dict:
    """Open a project, or copy a folder/.adx into a new one. The same unchanged source reopens its project."""
    p = pathlib.Path(path)
    if (p / "editor.json").is_file() and p.resolve().parent == OUT.resolve():
        return read(p.name)
    src, name = pick(p, song)
    if src is None:
        return {"choices": name}
    st = (p / "maidata.txt" if p.is_dir() and (p / "maidata.txt").is_file() else p).stat()
    source = f"{p.resolve()}|{name}|{st.st_mtime_ns}|{st.st_size}"
    for e in OUT.glob("*/editor.json"):
        if json.loads(e.read_text(encoding="utf-8")).get("source") == source:
            return {**read(e.parent.name), "resumed": True}
    d = fresh(re.sub(r"( \(edit\)( \d+)?)+$", "", name) + " (edit)")
    try:
        copy_song(src, d)
        take = as_take(d, name)
        take["name"] = f"Original · {take['name']}" if take["recipe"] else "Original"
        write_side(d, {"source": source, "takes": [take], "history": []})
        return read(d.name)
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)   # only ever the folder created above
        raise


def import_take(path: str, song: str | None = None) -> dict:
    p = pathlib.Path(path)
    src, name = pick(p, song)
    if src is None:
        return {"choices": name}
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp) / "take"
        d.mkdir()
        for f in src.iterdir():
            if f.name in ("maidata.txt", "recipe.json") or f.name.lower().startswith("track."):
                (d / pathlib.PureWindowsPath(f.name).name).write_bytes(f.read_bytes())
        return parsed(as_take(d, name))


def add_assets(audio: pathlib.Path, d: pathlib.Path):
    """track.mp3 (AstroDX expects mp3) and a placeholder cover."""
    if audio.suffix.lower() == ".mp3":
        shutil.copyfile(audio, d / "track.mp3")
    elif shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(audio), str(d / "track.mp3")], check=True)
    else:
        shutil.copyfile(audio, d / f"track{audio.suffix}")
        print(f"warning: no ffmpeg; copied as track{audio.suffix}, convert to track.mp3 for AstroDX")
    if not (d / "bg.png").exists():
        from PIL import Image
        Image.new("RGB", (1080, 1080), (24, 26, 40)).save(d / "bg.png")


def blank(audio: str, title: str, artist: str, bpms: list, first: float, slot: int, level: str) -> dict:
    d = fresh(f"{title} (edit)")
    d.mkdir(parents=True)
    try:
        add_assets(pathlib.Path(audio), d)
        text = serialize_chart(Chart([], [tuple(b) for b in bpms]))
        write_atomic(d / "maidata.txt", write_maidata([
            ("title", title), ("artist", artist), ("wholebpm", f"{bpms[0][2]:g}"), ("first", f"{first:.4f}"),
            (f"lv_{slot}", level), (f"des_{slot}", ""), (f"inote_{slot}", text)]))
        write_side(d, {"source": "", "takes": [], "history": []})
        return read(d.name)
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)
        raise


def save(folder: str, title: str, artist: str, first: float, charts: dict, takes: list, history: list,
         layers: dict | None = None) -> dict:
    """charts: {slot: {level, des, chart}}; chart is None for an untouched difficulty, whose text is kept as it was.
    layers: {slot: {base, clips}}, what the editor composed a chart from; only the editor reads it."""
    d = OUT / folder
    pairs = read_maidata(d / "maidata.txt")
    meta = dict(pairs)

    def put(key, value):
        if meta.get(key, "") != value:
            if key in meta:
                pairs[:] = [(k, value if k == key else v) for k, v in pairs]
            else:
                pairs.append((key, value))
            meta[key] = value

    put("title", title)
    put("artist", artist)
    if abs(float(meta.get("first") or 0) - first) > 1e-6:
        put("first", f"{first:.4f}")
    flags = {}
    for s, c in charts.items():
        put(f"lv_{s}", c["level"])
        put(f"des_{s}", c["des"])
        if c["chart"] is not None:
            put(f"inote_{s}", chart_text(c["chart"]))
            put("wholebpm", f"{c['chart']['bpms'][0][2]:g}")
        flags[s] = dict(check(parse_chart(meta[f"inote_{s}"]), c["level"]))
    for k, v in pairs:
        if not k.startswith("inote") and re.search(r"[\r\n]", v) and k in ("title", "artist"):
            raise ValueError(f"{k} must be a single line")
    side = json.loads((d / "editor.json").read_text(encoding="utf-8"))
    write_side(d, {**side, "takes": takes, "history": history,
                   "layers": {s: {**x, "text": meta[f"inote_{s}"]} for s, x in (layers or {}).items()}})
    write_atomic(d / "maidata.txt", write_maidata(pairs))
    return {"flags": flags}


def pack(folder: str, dest: str) -> dict:
    d, out = OUT / folder, pathlib.Path(dest)
    tmp = out.with_name(out.name + ".tmp")
    with zipfile.ZipFile(tmp, "w") as z:
        for f in sorted(d.iterdir()):
            if f.is_file() and f.name not in SIDECARS and f.suffix != ".tmp":
                z.write(f, f"{d.name}/{f.name}")
    os.replace(tmp, out)
    return {}
