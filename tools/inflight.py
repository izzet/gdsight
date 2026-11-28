#!/usr/bin/env python3
"""inflight.py — how many cuFile reads are in flight over a traced run, and where the time goes.

Reports the share of the read span spent at each in-flight depth (0 = no read in flight), the gaps with
nothing in flight, and the total time in other cuFile calls (handle and buffer registration), by thread.
Thread ids are the trace's "pid" field (see op_table.py). Standard library only.

Usage: inflight.py TRACE [--min-size BYTES]   (reads smaller than --min-size are left out)
"""
from __future__ import annotations

import argparse, collections, gzip, json

ap = argparse.ArgumentParser()
ap.add_argument("trace")
ap.add_argument("--min-size", type=int, default=0)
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
ops = [e for e in ev if e.get("name") in ("cuFileRead", "cuFileReadAsync")
       and int(e.get("args", {}).get("size", 0)) >= a.min_size]
other = [e for e in ev if e.get("cat") == "cufile" and e.get("name") in
         ("cuFileHandleRegister", "cuFileBufRegister", "cuFileBufDeregister")]
s0, s1 = min(o["ts"] for o in ops), max(o["ts"] + o["dur"] for o in ops)
pts = sorted([(o["ts"], 1) for o in ops] + [(o["ts"] + o["dur"], -1) for o in ops])
depth = collections.Counter(); cur = 0; last = s0; gaps = []
for t, d in pts:
    if t > last:
        depth[cur] += t - last
        if cur == 0:
            gaps.append(t - last)
    cur += d; last = t
span = s1 - s0
out = dict(reads=len(ops), span_ms=round(span / 1000, 1),
           share_by_depth={k: round(v / span, 3) for k, v in sorted(depth.items())},
           mean_depth=round(sum(k * v for k, v in depth.items()) / span, 2),
           no_read_ms=round(depth[0] / 1000, 1), gaps=len(gaps),
           gap_us_p50=sorted(gaps)[len(gaps) // 2] if gaps else 0,
           read_us_p50=sorted(o["dur"] for o in ops)[len(ops) // 2],
           other_cufile_calls={n: dict(calls=c, ms=round(sum(e["dur"] for e in other if e["name"] == n) / 1000, 1))
                               for n, c in collections.Counter(e["name"] for e in other).items()},
           threads=len({o.get("pid") for o in ops}))
print(json.dumps(out, indent=1))
