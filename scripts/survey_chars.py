import collections, pathlib, re, sys
root = pathlib.Path("dataset")
enc = collections.Counter(); chars = collections.Counter(); keys = collections.Counter()
brackets = collections.Counter()
for f in root.glob("*/maidata.txt"):
    b = f.read_bytes()
    try:
        t = b.decode("utf-8-sig"); enc["utf8"] += 1
    except UnicodeDecodeError:
        t = b.decode("cp932", errors="replace"); enc["cp932"] += 1
    for m in re.finditer(r"^&([A-Za-z_0-9]+)=", t, re.M):
        keys[re.sub(r"\d+$", "N", m.group(1))] += 1
    for m in re.finditer(r"^&inote_\d+=(.*?)(?=^&|\Z)", t, re.M | re.S):
        body = re.sub(r"\|\|[^\n]*", "", m.group(1))
        chars.update(body)
        for bm in re.finditer(r"\[([^\]]*)\]", body):
            brackets[re.sub(r"[0-9.]+", "N", bm.group(1))] += 1
print(enc); print(keys.most_common(60))
print(sorted(((repr(c), n) for c, n in chars.items()), key=lambda x: -x[1]))
print(brackets.most_common(30))
