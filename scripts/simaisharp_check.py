"""Ground-truth syntax check: SimaiSharp (tools/simaicheck) on (a) original corpus files, (b) our re-serialized
corpus charts, (c) any extra dirs given (e.g. generated examples). usage: simaisharp_check.py [extra_dir ...]"""
import json, pathlib, subprocess, sys, tempfile
from astromapper.simai import parse_chart, read_maidata, serialize_chart, write_maidata

EXE = pathlib.Path("tools/simaicheck/bin/out/simaicheck.exe")


def run(target) -> list[dict]:
    r = subprocess.run([str(EXE), str(target)], capture_output=True, text=True, encoding="utf-8")
    return [json.loads(l) for l in r.stdout.splitlines() if l.startswith("{")]


tmp = pathlib.Path(tempfile.mkdtemp(dir=r"C:\Users\PurinNyova\AppData\Local\Temp\opencode"))
ours = 0
for i, p in enumerate(sorted(pathlib.Path("dataset").glob("*/maidata.txt"))):
    kv = read_maidata(p)
    pairs = []
    for k, v in kv:
        if k.startswith("inote_") and v.strip():
            try:
                pairs.append((k, serialize_chart(parse_chart(v)))); ours += 1
            except Exception:
                pass
    if pairs:
        (tmp / str(i)).mkdir()
        (tmp / str(i) / "maidata.txt").write_text(write_maidata(pairs), encoding="utf-8")
res = {"corpus_original": run("dataset"), "corpus_reserialized": run(tmp)}
for d in sys.argv[1:]:
    res[d] = run(d)
summ = {}
for k, rows in res.items():
    fails = [r for r in rows if not r["ok"]]
    summ[k] = dict(charts=len(rows), ok=len(rows) - len(fails), rate=(len(rows) - len(fails)) / max(len(rows), 1),
                   errors=dict(__import__("collections").Counter(r["error"].split(":")[0] for r in fails)),
                   examples=[(r["file"], r["key"]) for r in fails[:3]])
print(json.dumps(summ, indent=1))
json.dump(summ, open("reports/simaisharp_check.json", "w"), indent=1)
