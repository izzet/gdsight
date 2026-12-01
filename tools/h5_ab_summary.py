#!/usr/bin/env python3
"""h5_ab_summary.py — summarize h5_m2d_runs.sh output (one JSON line per H5Dread): per file set, file, driver and
variant, the min / median / max read time over repetitions, GB/s at the median, and whether every run verified.

Usage: h5_ab_summary.py RUNS.jsonl [--markdown]
"""
import json, statistics, sys
from collections import defaultdict

rows = [json.loads(l) for l in open(sys.argv[1]) if l.strip().startswith("{")]
md = "--markdown" in sys.argv
g = defaultdict(list)
for r in rows:
    if r.get("failed"):
        g[(r.get("set", "?"), r.get("file", "?"), r.get("driver", "?"), r["variant"])].append(None)
        continue
    g[(r["set"], r["file"], r["driver"], r["variant"])].append(r)
order = {"sec2": 0, "gds": 1, "gdshost": 2}
vorder = {"h523": 0, "ptr": 1, "m2d": 2}
if md:
    print("| set | file | chunk | driver | variant | n | read s (min / median / max) | GB/s (median) | verified |")
    print("|---|---|---|---|---|---|---|---|---|")
for k in sorted(g, key=lambda k: (k[0], k[1], order.get(k[2], 9), vorder.get(k[3], 9))):
    rs = [r for r in g[k] if r]
    if not rs:
        print(k, "all failed"); continue
    t = sorted(r["read_s"] for r in rs)
    med = statistics.median(t)
    nbytes = 4
    for d in rs[0]["shape"]:
        nbytes *= d or 1
    ok = all(r["check"] for r in rs) and len(rs) == len(g[k])
    ch = "x".join(str(c) for c in rs[0]["chunk"] if c) if rs[0]["chunk"][0] else "contig"
    if md:
        print(f"| {k[0]} | {k[1]} | {ch} | {k[2]} | {k[3]} | {len(rs)} | {t[0]:.3f} / {med:.3f} / {t[-1]:.3f} | "
              f"{nbytes / med / 1e9:.2f} | {'yes' if ok else 'NO'} |")
    else:
        print(f"{k[0]:5} {k[1]:12} {ch:9} {k[2]:8} {k[3]:5} n={len(rs)} {t[0]:8.3f} {med:8.3f} {t[-1]:8.3f} "
              f"{nbytes / med / 1e9:6.2f} GB/s ok={ok}")
