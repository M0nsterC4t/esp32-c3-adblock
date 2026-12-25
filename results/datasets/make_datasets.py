# Build blocked.txt / clean.txt for tools/bench_device.py (seeded, reproducible).
import random, zipfile, io, csv
blocked = set()
for l in open("sb_hosts.txt", encoding="utf-8", errors="ignore"):
    p = l.split()
    if len(p) >= 2 and p[0] in ("0.0.0.0", "127.0.0.1") and "." in p[1] and p[1] not in ("0.0.0.0", "localhost", "local", "broadcasthost"):
        blocked.add(p[1].lower())
for l in open("hz_light.txt", encoding="utf-8", errors="ignore"):
    l = l.strip().lower()
    if l and not l.startswith("#"): blocked.add(l)
def is_blocked(d):
    parts = d.split(".")
    return any(".".join(parts[i:]) in blocked for i in range(len(parts) - 1))
rnd = random.Random(42)
sb = sorted(d for d in blocked)
open("blocked.txt", "w").write("\n".join(rnd.sample(sb, 2000)) + "\n")
with zipfile.ZipFile("tranco.zip") as z:
    rows = csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]), encoding="utf-8"))
    clean = []
    for rank, dom in rows:
        if not is_blocked(dom.lower()): clean.append(dom.lower())
        if len(clean) >= 2000: break
open("clean.txt", "w").write("\n".join(clean) + "\n")
print(len(blocked), "blocked domains in sources; wrote 2000 blocked, 2000 clean (Tranco rank <=", rank, ")")
