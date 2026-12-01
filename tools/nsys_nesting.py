#!/usr/bin/env python3
"""nsys_nesting.py — what an Nsight Systems report shows inside each range of a given NVTX name.

For each NVTX range named PARENT (e.g. cuFileWriteAsync), finds the events that start inside it, split by whether they
are on the parent's own thread or on another thread of the process:
  - other NVTX ranges (by name), with the share of their time that falls inside parents
  - eBPF syscall events (SYSCALL table, --syscall=process-tree), by name
  - CUDA API calls (CUPTI runtime/driver table), by name
and prints the parent's duration p50/p90/sum. It uses only what the report recorded; it adds nothing nsys does not
have. Usage: nsys_nesting.py REPORT.sqlite PARENT [PARENT ...]
"""
from __future__ import annotations

import bisect, collections, json, sqlite3, sys

db, parents = sys.argv[1], sys.argv[2:]
q = sqlite3.connect(db)
S = dict(q.execute("select id,value from StringIds"))
tables = {r[0] for r in q.execute("select name from sqlite_master where type='table'")}


def q50(v, p):
    v = sorted(v); return round(v[int(p * (len(v) - 1))], 3) if v else None


nv = [(s, e, t, txt or S.get(tid, "?")) for s, e, t, txt, tid in
      q.execute("select start,end,globalTid,text,textId from NVTX_EVENTS where end is not null and end > start")]
streams = {"nvtx": [(s, e, t, n) for s, e, t, n in nv]}
if "SYSCALL" in tables:
    streams["syscall"] = [(s, e, t, S.get(n, str(n))) for s, e, t, n in q.execute("select start,end,globalTid,nameId from SYSCALL")]
if "CUPTI_ACTIVITY_KIND_RUNTIME" in tables:
    streams["cuda_api"] = [(s, e, t, S.get(n, str(n))) for s, e, t, n in
                           q.execute("select start,end,globalTid,nameId from CUPTI_ACTIVITY_KIND_RUNTIME")]
for k in streams:
    streams[k].sort()
starts = {k: [x[0] for x in v] for k, v in streams.items()}

out = {}
for p in parents:
    ps = [x for x in nv if x[3] == p]
    r = dict(n=len(ps), dur_ms_p50=q50([(e - s) / 1e6 for s, e, _, _ in ps], .5),
             dur_ms_p90=q50([(e - s) / 1e6 for s, e, _, _ in ps], .9), dur_ms_sum=round(sum(e - s for s, e, _, _ in ps) / 1e6, 1),
             threads=len({t for _, _, t, _ in ps}))
    for k, ev in streams.items():
        same, other = collections.Counter(), collections.Counter()
        for s, e, t, _ in ps:
            for i in range(bisect.bisect_left(starts[k], s), bisect.bisect_right(starts[k], e)):
                es, ee, et, en = ev[i]
                if en == p and es == s:
                    continue
                (same if et == t else other)[en] += 1
        r[k + "_same_thread"] = same.most_common(8)
        r[k + "_other_threads"] = other.most_common(8)
    out[p] = r
print(json.dumps(out, indent=1))
