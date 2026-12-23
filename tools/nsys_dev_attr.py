#!/usr/bin/env python3
"""nsys_dev_attr.py — device commands per NVTX range class, from an Nsight Systems report alone.

Tests whether a user of Nsight Systems (with --ftrace=block/block_rq_issue,...) can attribute device read commands to
the application's operations without GDSight: each block_rq_issue read event is assigned to the innermost NVTX range
of the listed names that is open on the same thread (ftrace common_pid = the issuing thread id) at the event's time.
Prints per range name: ranges, requests, request bytes, and command sizes; plus the commands left unattributed (and
the threads that issued them). It adds nothing nsys did not record. Usage: nsys_dev_attr.py REPORT.sqlite NAME [NAME ...]
"""
from __future__ import annotations

import bisect, collections, json, sqlite3, sys

db, names = sys.argv[1], sys.argv[2:]
q = sqlite3.connect(db)
S = dict(q.execute("select id,value from StringIds"))
types = {r[0]: S.get(r[2], "") for r in q.execute("select * from GENERIC_EVENT_TYPES")}
fields = collections.defaultdict(dict)
for t, i, n in q.execute("select typeId,fieldIdx,fieldNameId from GENERIC_EVENT_TYPE_FIELDS"):
    fields[t][i] = S.get(n)
rq = [t for t, n in types.items() if n == "block:block_rq_issue"]
if not rq:
    sys.exit("no block:block_rq_issue events in this report (profile with --ftrace=block/block_rq_issue)")
ev = collections.defaultdict(dict); ts = {}
for gid, t in q.execute("select genericEventId,timestamp from GENERIC_EVENTS where typeId=?", (rq[0],)):
    ts[gid] = t
for gid, i, iv, uv, fv, dv in q.execute("select d.genericEventId,d.fieldIdx,d.intVal,d.uintVal,d.floatVal,d.doubleVal from "
                                         "GENERIC_EVENT_DATA d join GENERIC_EVENTS e using(genericEventId) where e.typeId=?", (rq[0],)):
    ev[gid][fields[rq[0]][i]] = next((x for x in (iv, uv, fv, dv) if x is not None), None)
cmds = []
for gid, f in ev.items():
    rwbs = f.get("rwbs")   # char[10] exported as its leading bytes packed little-endian in an integer ("RA" = 16722)
    if isinstance(rwbs, int):
        rwbs = rwbs.to_bytes(8, "little").rstrip(b"\0").decode(errors="replace")
    if rwbs is not None and "R" not in str(rwbs):
        continue
    cmds.append((ts[gid], int(f.get("common_pid") or 0), int(f.get("bytes") or 0)))
# NVTX ranges of the requested names, per thread id (globalTid low 24 bits hold the tid in nsys exports)
ranges = collections.defaultdict(list)
for s, e, g, txt, tid in q.execute("select start,end,globalTid,text,textId from NVTX_EVENTS where end is not null"):
    n = txt or S.get(tid)
    if n in names:
        ranges[g & 0xFFFFFF].append((s, e, n))
for v in ranges.values():
    v.sort()
out = {n: dict(ranges=sum(1 for v in ranges.values() for r in v if r[2] == n), cmds=0, MiB=0.0, sizes=collections.Counter()) for n in names}
un = collections.Counter(); un_bytes = 0
for t, pid, b in cmds:
    best = None
    for s, e, n in ranges.get(pid, ()):
        if s > t:
            break
        if e >= t and (best is None or s >= best[0]):
            best = (s, e, n)
    if best:
        o = out[best[2]]; o["cmds"] += 1; o["MiB"] += b / 2**20; o["sizes"][b] += 1
    else:
        un[pid] += 1; un_bytes += b
for o in out.values():
    o["MiB"] = round(o["MiB"], 2); o["sizes"] = o["sizes"].most_common(4)
out["unattributed"] = dict(cmds=sum(un.values()), MiB=round(un_bytes / 2**20, 2), top_threads=un.most_common(4))
print(json.dumps(out, indent=1))
