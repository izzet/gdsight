# timeline.py: per-thread busy time and phase spans from op_table's CSV + cuFile handle register event
import csv, gzip, json, sys, collections
rows = list(csv.DictReader(open(sys.argv[1])))
print(collections.Counter((r["cls"], r["size"]) for r in rows))
ops = [r for r in rows if r["kind"] == "cuFile" or r["size"] == sys.argv[3]]
reg = []
for l in gzip.open(sys.argv[2], "rt"):
    l = l.strip().rstrip(",")
    if '"cuFileHandleRegister"' in l:
        reg.append(json.loads(l))
t0 = min(int(r["ts"]) for r in ops); t1 = max(int(r["ts"]) + int(r["dur"]) for r in ops)
for e in reg:
    print("cuFileHandleRegister ts-rel_us", e["ts"] - t0, "dur_us", e.get("dur"))
print("ops span (first op start -> last op end) ms: %.1f" % ((t1 - t0) / 1e3))
by = collections.defaultdict(list)
for r in ops:
    by[(r["kind"], r["tid"])].append(r)
for (k, t), rs in sorted(by.items()):
    s = min(int(r["ts"]) for r in rs); e = max(int(r["ts"]) + int(r["dur"]) for r in rs)
    busy = sum(int(r["dur"]) for r in rs)
    print(f"{k:6} tid={t} n={len(rs)} start+{(s-t0)/1e3:.1f}ms end+{(e-t0)/1e3:.1f}ms busy={busy/1e3:.1f}ms "
          f"sizes={sorted(set(r['size'] for r in rs))} devB={sum(int(r['dev_bytes'] or 0) for r in rs)}")
big = sorted((int(r["ts"]), int(r["dur"])) for r in ops if r["kind"] == "cuFile")
if big:
    print("cuFile n", len(big), "first dur us", big[0][1], "median rest us", sorted(d for _, d in big[1:])[len(big) // 2 - 1])
