#!/usr/bin/env python3
"""read_gaps.py — busy vs idle time of the storage reads in one traced run.

Takes the read events of one API (default cuFileRead), keeps those after --after-s seconds from the first
event (to skip the write phase), merges overlapping reads into busy intervals, and reports: span from first
to last read, busy time, idle time, the largest idle gaps (with what else ran in them: NVMe commands, writes),
read bytes and the rate while busy. Shows whether a slow restore is slow I/O or waiting between I/Os.
Usage: read_gaps.py TRACE [--api cuFileRead] [--after-s S] [--top 8]
"""
import argparse, gzip, json

ap = argparse.ArgumentParser(); ap.add_argument("trace"); ap.add_argument("--api", default="cuFileRead")
ap.add_argument("--after-s", type=float, default=0); ap.add_argument("--top", type=int, default=8); a = ap.parse_args()
ev = []
for ln in gzip.open(a.trace, "rt", errors="replace"):
    ln = ln.strip().rstrip(",")
    if ln.startswith('{"id'):
        try:
            ev.append(json.loads(ln))
        except ValueError:
            pass
t0 = min(e["ts"] for e in ev if "ts" in e)
rd = sorted((e for e in ev if e.get("name") == a.api and e["ts"] - t0 >= a.after_s * 1e6), key=lambda e: e["ts"])
if not rd:
    raise SystemExit("no reads")
busy, cur = [], [rd[0]["ts"], rd[0]["ts"] + rd[0].get("dur", 0)]
for e in rd[1:]:
    s, en = e["ts"], e["ts"] + e.get("dur", 0)
    if s <= cur[1]:
        cur[1] = max(cur[1], en)
    else:
        busy.append(cur); cur = [s, en]
busy.append(cur)
span = busy[-1][1] - busy[0][0]; b = sum(x[1] - x[0] for x in busy)
nbytes = sum(int((e.get("args") or {}).get("size", 0)) for e in rd)
gaps = sorted(((busy[i + 1][0] - busy[i][1], busy[i][1], busy[i + 1][0]) for i in range(len(busy) - 1)), reverse=True)
print(f"{a.api}: {len(rd)} reads, {nbytes / 2**30:.2f} GiB, span {span / 1e6:.2f} s from +{(busy[0][0] - t0) / 1e6:.1f} s, "
      f"busy {b / 1e6:.2f} s, idle {(span - b) / 1e6:.2f} s in {len(busy) - 1} gaps, "
      f"rate while busy {nbytes / 2**30 / (b / 1e6):.2f} GiB/s")
for g, s, e in gaps[:a.top]:
    inside = [x for x in ev if s < x.get("ts", 0) < e]
    nv = sum(1 for x in inside if x.get("name") == "nvme_setup_cmd")
    wr = sum(1 for x in inside if x.get("name") in ("cuFileWrite", "pwrite", "pwrite64"))
    print(f"  gap {g / 1e3:8.1f} ms at +{(s - t0) / 1e6:.2f} s: {nv} NVMe cmds, {wr} writes inside")
