#!/usr/bin/env python3
"""async_inside.py — does cuFile's stream ("async") API do its I/O inside the call, and is a store backlog left?

For a GDSight trace of a process using cuFileWriteAsync / cuFileReadAsync, per direction:
  ops                 number of async calls
  call_ms p50/p90     time inside the call (the enqueue)
  cmds_inside         NVMe commands of that direction issued while one of its async calls was still running
  MiB_inside p50      bytes of those commands per call: ~op size means the call did the I/O itself
And, for the store-then-retrieve pattern of a KV cache:
  first_read_ts       first cuFileReadAsync (when retrieval starts)
  write_cmds_after_first_read / MiB   device writes still being issued after retrieval started (store backlog)
  last_write_after_first_read_ms      how long the backlog lasted past the first read
Device commands are the trace's nvme_setup_cmd events; their "op" is the Linux block request op (0 = read,
1 = write). Times in the trace are microseconds. Standard library only.

Usage: async_inside.py TRACE.pfw.gz [--json OUT]
"""
from __future__ import annotations

import argparse, bisect, gzip, json

ap = argparse.ArgumentParser()
ap.add_argument("trace")
ap.add_argument("--json")
a = ap.parse_args()

ev = []
for ln in gzip.open(a.trace, "rt", errors="replace"):
    ln = ln.strip().rstrip(",")
    if ln[:1] == "{":
        try:
            ev.append(json.loads(ln))
        except ValueError:
            pass


def q(v, p):
    return round(sorted(v)[int(p * (len(v) - 1))], 2) if v else None


cmds = {1: [], 0: []}
for e in ev:
    if e.get("name") == "nvme_setup_cmd":
        op = int(e.get("args", {}).get("op", 0))
        if op in cmds:
            cmds[op].append((e["ts"], e["args"].get("size", 0)))
for k in cmds:
    cmds[k].sort()

out = {"trace": a.trace}
for name, op in (("cuFileWriteAsync", 1), ("cuFileReadAsync", 0)):
    ops = sorted((e for e in ev if e.get("name") == name), key=lambda e: e["ts"])
    ts = [t for t, _ in cmds[op]]
    inside, per = 0, []
    for o in ops:
        i, j = bisect.bisect_left(ts, o["ts"]), bisect.bisect_right(ts, o["ts"] + o["dur"])
        inside += j - i
        per.append(sum(cmds[op][k][1] for k in range(i, j)) / 2**20)
    out[name] = dict(ops=len(ops), op_MiB_p50=q([e["args"].get("size", 0) / 2**20 for e in ops], .5),
                     call_ms_p50=q([o["dur"] / 1000 for o in ops], .5), call_ms_p90=q([o["dur"] / 1000 for o in ops], .9),
                     device_cmds=len(ts), cmds_inside=inside, MiB_inside_p50=q(per, .5), MiB_inside_p90=q(per, .9))

reads = sorted(e["ts"] for e in ev if e.get("name") == "cuFileReadAsync")
if reads:
    r0, r1 = reads[0], reads[-1]
    after = [(t, s) for t, s in cmds[1] if r0 <= t <= r1]   # store writes still issued during retrieval
    out["backlog"] = dict(retrieval_span_ms=round((r1 - r0) / 1000, 1), write_cmds_after_first_read=len(after),
                          write_MiB_after_first_read=round(sum(s for _, s in after) / 2**20, 1),
                          last_write_after_first_read_ms=round((after[-1][0] - r0) / 1000, 1) if after else 0.0,
                          total_write_MiB=round(sum(s for _, s in cmds[1]) / 2**20, 1))
print(json.dumps(out, indent=1))
if a.json:
    open(a.json, "w").write(json.dumps(out, indent=1))
