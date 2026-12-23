#!/usr/bin/env python3
"""trace_summary.py — what a traced run did, by event name, before any per-op attribution.

For runs whose data files cannot be mapped afterwards (deleted or recreated files, so op_table.py's FIEMAP
step has nothing to map): per event name, count, total and median duration, bytes moved, threads; every
cuFileBufRegister (size, duration, rate); and a timeline of bytes per --bin-ms window for each I/O event.
Thread ids are the trace's "pid" field (see op_table.py).

Usage: trace_summary.py TRACE [--bin-ms 500] [--json OUT.json]
"""
from __future__ import annotations

import argparse, collections, gzip, json, statistics

IO_EVENTS = ("cuFileRead", "cuFileWrite", "cuFileReadAsync", "cuFileWriteAsync", "batchentry",
             "pread64", "pwrite64", "pread", "pwrite", "read", "write", "preadv", "pwritev", "nvme_setup_cmd")


def load(path):
    with gzip.open(path, "rt", errors="replace") as f:
        for ln in f:
            ln = ln.strip().rstrip(",")
            if ln[:1] == "{":
                try:
                    yield json.loads(ln)
                except ValueError:
                    pass


def nbytes(e):
    a = e.get("args") or {}
    for k in ("size", "ret", "count", "nbytes", "bytes", "len"):
        v = a.get(k)
        if isinstance(v, (int, float)) and v > 0:
            return int(v)
        if isinstance(v, str) and v.isdigit():
            return int(v)
    return 0


ap = argparse.ArgumentParser()
ap.add_argument("trace")
ap.add_argument("--bin-ms", type=float, default=500)
ap.add_argument("--json")
a = ap.parse_args()

by = collections.defaultdict(lambda: dict(n=0, dur=[], bytes=0, threads=set(), sizes=collections.Counter()))
regs, io, t0 = [], [], None
for e in load(a.trace):
    name, ts = e.get("name"), e.get("ts")
    if name is None or ts is None:
        continue
    t0 = ts if t0 is None else min(t0, ts)
    d = by[name]; d["n"] += 1; d["dur"].append(e.get("dur", 0) or 0); b = nbytes(e); d["bytes"] += b
    d["threads"].add(e.get("pid")); d["sizes"][b] += 1
    if name == "cuFileBufRegister":
        regs.append(e)
    if name in IO_EVENTS:
        io.append((ts, name, b))

rows = []
for name, d in sorted(by.items(), key=lambda kv: -sum(kv[1]["dur"])):
    rows.append(dict(name=name, count=d["n"], total_ms=round(sum(d["dur"]) / 1e3, 1),
                     median_us=round(statistics.median(d["dur"]), 1), MiB=round(d["bytes"] / 2**20, 1),
                     threads=len(d["threads"]), top_sizes=d["sizes"].most_common(3)))
print(f"{'event':34s} {'count':>8s} {'total_ms':>10s} {'med_us':>9s} {'MiB':>9s} {'thr':>4s}  top sizes")
for r in rows:
    print(f"{r['name'][:34]:34s} {r['count']:8d} {r['total_ms']:10.1f} {r['median_us']:9.1f} {r['MiB']:9.1f} "
          f"{r['threads']:4d}  {r['top_sizes']}")

reg_rows = []
for r in sorted(regs, key=lambda e: e["ts"]):
    n = nbytes(r); dur = r.get("dur", 0) or 0
    reg_rows.append(dict(at_ms=round((r["ts"] - t0) / 1e3, 1), MiB=round(n / 2**20, 1),
                         dur_ms=round(dur / 1e3, 1), ms_per_GiB=round(dur / 1e3 / (n / 2**30), 1) if n else None,
                         thread=r.get("pid")))
print(f"\ncuFileBufRegister: {len(reg_rows)} calls, {sum(x['MiB'] for x in reg_rows) / 1024:.2f} GiB, "
      f"{sum(x['dur_ms'] for x in reg_rows) / 1e3:.2f} s")
for x in reg_rows[:20]:
    print("  ", x)

bins = collections.defaultdict(lambda: collections.Counter())
for ts, name, b in io:
    bins[int((ts - t0) / 1e3 // a.bin_ms)][name] += b
names = sorted({n for c in bins.values() for n in c})
print(f"\nMiB per {a.bin_ms:.0f} ms window (from first event):")
print(f"{'t_s':>7s} " + " ".join(f"{n[:14]:>14s}" for n in names))
timeline = []
for k in sorted(bins):
    c = bins[k]
    if sum(c.values()) < 2**20:
        continue
    timeline.append(dict(t_s=round(k * a.bin_ms / 1e3, 2), **{n: round(c[n] / 2**20, 1) for n in names}))
    print(f"{k * a.bin_ms / 1e3:7.2f} " + " ".join(f"{c[n] / 2**20:14.1f}" for n in names))
if a.json:
    json.dump(dict(events=rows, registrations=reg_rows, timeline=timeline), open(a.json, "w"), indent=1, default=list)
