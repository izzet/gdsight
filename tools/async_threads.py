#!/usr/bin/env python3
"""async_threads.py — who issues the device I/O of cuFile's stream ("async") calls, and how much KV each round moves.

For a GDSight trace of a store-then-retrieve KV workload (LMCache GDS tier):
  - per direction: of the NVMe commands issued while an async call of that direction was running, the share
    issued by the calling thread itself (synchronous: the call does the I/O) vs by other threads (cuFile's
    workers: the call only waited, e.g. on a full queue);
  - store ops enqueued before / after the first cuFileReadAsync (round 1 stores vs round 2 stores of misses) and the
    retrieved bytes (cuFileReadAsync ops), so rounds can be compared across runs.
Thread ids are the trace's "pid" field (DataCrumbs' chrome writer swaps pid/tid; see op_table.py). Device commands are
nvme_setup_cmd events with the Linux block op (0 = read, 1 = write). Standard library only.

Usage: async_threads.py TRACE.pfw.gz
"""
from __future__ import annotations

import bisect, collections, gzip, json, sys

ev = []
for ln in gzip.open(sys.argv[1], "rt", errors="replace"):
    ln = ln.strip().rstrip(",")
    if ln[:1] == "{":
        try:
            ev.append(json.loads(ln))
        except ValueError:
            pass
cmds = {0: [], 1: []}
for e in ev:
    if e.get("name") == "nvme_setup_cmd":
        op = int(e.get("args", {}).get("op", -1))
        if op in cmds:
            cmds[op].append((e["ts"], e.get("pid"), e["args"].get("size", 0)))
for k in cmds:
    cmds[k].sort()
out = {}
for name, op in (("cuFileWriteAsync", 1), ("cuFileReadAsync", 0)):
    ops = sorted((e for e in ev if e.get("name") == name), key=lambda e: e["ts"])
    ts = [c[0] for c in cmds[op]]
    same = other = 0
    callers = collections.Counter()
    for o in ops:
        callers[o.get("pid")] += 1
        i, j = bisect.bisect_left(ts, o["ts"]), bisect.bisect_right(ts, o["ts"] + o["dur"])
        for k in range(i, j):
            if cmds[op][k][1] == o.get("pid"):
                same += 1
            else:
                other += 1
    issuers = collections.Counter(c[1] for c in cmds[op])
    out[name] = dict(ops=len(ops), MiB=round(sum(e["args"].get("size", 0) for e in ops) / 2**20, 1),
                     caller_threads=len(callers), cmds_inside_by_caller=same, cmds_inside_by_other_threads=other,
                     issuing_threads_top=issuers.most_common(4))
reads = sorted(e["ts"] for e in ev if e.get("name") == "cuFileReadAsync")
writes = sorted((e for e in ev if e.get("name") == "cuFileWriteAsync"), key=lambda e: e["ts"])
if reads:
    r0 = reads[0]
    pre = [w for w in writes if w["ts"] < r0]
    post = [w for w in writes if w["ts"] >= r0]
    last_pre_end = max((w["ts"] + w["dur"] for w in pre), default=r0)
    out["rounds"] = dict(
        round1_store_ops=len(pre), round1_store_MiB=round(sum(w["args"].get("size", 0) for w in pre) / 2**20, 1),
        round2_store_ops=len(post), round2_store_MiB=round(sum(w["args"].get("size", 0) for w in post) / 2**20, 1),
        retrieved_MiB=out["cuFileReadAsync"]["MiB"],
        last_round1_store_call_end_to_first_read_ms=round((r0 - last_pre_end) / 1000, 1),
        round1_write_cmds_after_first_read=sum(1 for t, _, _ in cmds[1] if t >= r0 and t <= r0 + 5e6 and not post))
print(json.dumps(out, indent=1))
