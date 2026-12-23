"""What the desktop app (gui/) calls: `gui_bridge.py COMMAND` with JSON arguments on stdin. The last stdout line is the
JSON result; on failure the last stderr line is the message shown to the user."""
import json, sys, traceback

from astromapper import project
from astromapper.download import download


def tempo(audio):
    from astromapper import timing
    from astromapper.generate import segs_to_bpms
    segs, first = timing.estimate(audio)
    return {"bpms": segs_to_bpms(segs), "first": float(first)}


def generate_take(folder, bpms, first, slot, level, touch, checkpoint, seed, temperature):
    """A whole-song take on the project's own tempo map, so it lines up with the working chart."""
    import torch
    from astromapper.features import load_audio, log_mel
    from astromapper.generate import generate, load_model, recipe
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    audio = project.track(project.OUT / folder)
    model = load_model(checkpoint, dev)
    ch = generate(model, log_mel(load_audio(audio), dev), [tuple(b) for b in bpms], first, slot, level, touch,
                  temperature=temperature, seed=seed, device=dev,
                  progress=lambda i, n: print(f"window {i}/{n}", flush=True))
    take = {"name": "", "first": first, "audio": project.sha(audio),
            "recipe": {**recipe(checkpoint), "seed": seed, "temperature": temperature, "touch": touch},
            "charts": {str(slot): {"level": level, "text": project.serialize_chart(ch)}}}
    return project.parsed(take)


def fill(folder, chart, first, slot, level, start, end, touch, checkpoint, seed):
    """Regenerate beats [start, end) from the music and the notes on both sides."""
    from astromapper.generate import recipe
    from inpaint import main
    print("Reading the music", flush=True)
    r = main(str(project.track(project.OUT / folder)), project.chart_text(chart), first, slot, level, start * 24, end * 24,
             touch=touch, seed=seed, checkpoint=checkpoint)
    return {"groups": r["groups"], "recipe": {**recipe(checkpoint), "seed": seed, "touch": touch}}


COMMANDS = {"download": download, "tempo": tempo, "take": generate_take, "fill": fill, "read": project.read,
            "open": project.open_song, "import_take": project.import_take, "blank": project.blank,
            "save": project.save, "pack": project.pack}

if __name__ == "__main__":
    try:
        result = COMMANDS[sys.argv[1]](**json.load(sys.stdin.buffer))
        print(json.dumps(result), flush=True)
    except Exception as e:
        traceback.print_exc()
        sys.exit(" ".join(str(e).split()) or type(e).__name__)
