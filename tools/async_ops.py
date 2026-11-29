#!/usr/bin/env python3
"""async_ops.py — what cuFile's stream API (cuFileReadAsync / cuFileWriteAsync) turns into below cuFile.

For stream-async ops the uprobe window covers only the enqueue; the I/O runs later on cuFile's own threads.
This attributes the libc preads/pwrites and NVMe commands to the async ops by ADDRESS: a pread belongs to
the async op whose byte range (rounded out to 4 KiB) contains it, among async ops enqueued before it. It
reports per direction: op count and sizes, the preads/pwrites under them (sizes, threads, how many in
flight at once), P2P mappings, NVMe commands and their sizes, and the time from first to last child.
Thread ids are the trace's "pid" field (see op_table.py). Standard library only.

Usage: async_ops.py TRACE [--window-ms A,B]   (restrict to a time window, ms from the first async op)
"""
from __future__ import annotations

import argparse, bisect, collections, gzip, json

ap = argparse.ArgumentParser()
ap.add_argument("trace")
ap.add_argument("--window-ms", default="")
a = ap.parse_args()

ev = []
with gzip.open(a.trace, "rt", errors="replace") as f:
    for ln in f:
        ln = ln.strip().rstrip(",")
        if ln[:1] == "{":
            try:
                ev.append(json.loads(ln))
            except ValueError:
                pass
asyn = [e for e in ev if e.get("name") in ("cuFileReadAsync", "cuFileWriteAsync") and e.get("args", {}).get("size")]
t0 = min(e["ts"] for e in asyn)
lo, hi = (float(x) * 1000 + t0 for x in a.window_ms.split(",")) if a.window_ms else (float("-inf"), float("inf"))
G = 4096


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))] if xs else None


out = {}
for api, child in (("cuFileReadAsync", "pread"), ("cuFileWriteAsync", "pwrite")):
    ops = sorted([e for e in asyn if e["name"] == api and lo <= e["ts"] <= hi], key=lambda e: e["ts"])
    if not ops:
        continue
    kids = sorted([e for e in ev if e.get("name") == child and e.get("cat") == "cufile"
                   and e.get("args", {}).get("size") and lo <= e["ts"] <= hi + 60e6], key=lambda e: e["ts"])
    # attribute each child to the latest-enqueued async op (enqueued before it) whose range contains it
    starts = [o["ts"] for o in ops]
    owner = {}
    for k in kids:
        ko, ke = int(k["args"].get("offset", 0)), int(k["args"].get("offset", 0)) + int(k["args"]["size"])
        j = bisect.bisect_right(starts, k["ts"]) - 1
        while j >= 0 and k["ts"] - ops[j]["ts"] < 60e6:
            o = ops[j]; oo, os_ = int(o["args"]["offset"]), int(o["args"]["size"])
            if oo - oo % G <= ko and ke <= oo + os_ + (-(oo + os_)) % G:
                owner[id(k)] = j
                break
            j -= 1
    mine = [k for k in kids if id(k) in owner]
    pts = sorted([(k["ts"], 1) for k in mine] + [(k["ts"] + k["dur"], -1) for k in mine])
    depth = collections.Counter(); cur = 0; last = pts[0][0] if pts else 0
    for t, d in pts:
        depth[cur] += t - last; cur += d; last = t
    span = (max(k["ts"] + k["dur"] for k in mine) - min(k["ts"] for k in mine)) if mine else 0
    busy = span - depth.get(0, 0)
    out[api] = dict(
        ops=len(ops), op_MiB=round(sum(int(o["args"]["size"]) for o in ops) / 2**20, 1),
        op_size_top=collections.Counter(int(o["args"]["size"]) for o in ops).most_common(4),
        op_offset_4k_aligned=sum(1 for o in ops if int(o["args"]["offset"]) % G == 0),
        children=len(mine), children_unattributed=len(kids) - len(mine),
        child_MiB=round(sum(int(k["args"]["size"]) for k in mine) / 2**20, 1),
        child_size_top=collections.Counter(int(k["args"]["size"]) for k in mine).most_common(4),
        child_threads=len({k.get("pid") for k in mine}),
        child_dur_us_p50=pct([k["dur"] for k in mine], 50), child_dur_us_p99=pct([k["dur"] for k in mine], 99),
        child_span_ms=round(span / 1000, 1),
        child_GiB_s_over_span=round(sum(int(k["args"]["size"]) for k in mine) / (span / 1e6) / 2**30, 3) if span else None,
        in_flight_share={d: round(v / span, 3) for d, v in sorted(depth.items()) if span} if span else {},
        enqueue_us_p50=pct([o["dur"] for o in ops], 50))
nv = [e for e in ev if e.get("name") == "nvme_setup_cmd" and lo <= e["ts"] <= hi + 60e6]
out["nvme"] = {d: dict(cmds=len(c), MiB=round(sum(x["args"].get("size", 0) for x in c) / 2**20, 1),
                       size_top=collections.Counter(x["args"].get("size") for x in c).most_common(4))
               for d, c in (("read", [x for x in nv if int(x["args"].get("op", 0)) == 0]),
                            ("write", [x for x in nv if int(x["args"].get("op", 0)) == 1]))}
out["p2p_maps"] = sum(1 for e in ev if e.get("name") in ("pci_p2pdma_map_segment", "__pci_p2pdma_update_state") and lo <= e["ts"] <= hi + 60e6)
out["span_ms"] = round((max(e["ts"] for e in asyn) - t0) / 1000, 1)
print(json.dumps(out, indent=1))
