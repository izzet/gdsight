#!/usr/bin/env python3
"""nsys_ftrace_events.py — list the ftrace events an Nsight Systems report holds, with their fields and examples.

Usage: nsys_ftrace_events.py REPORT.sqlite [--examples N]
Prints, per ftrace event type (GENERIC_EVENT_TYPES names like "kprobes:x" or "uprobes:y"), the count, the non-common
fields, up to N example records, and the most common values of a 'size' field when there is one.
"""
import argparse, collections, sqlite3

ap = argparse.ArgumentParser(); ap.add_argument("db"); ap.add_argument("--examples", type=int, default=2)
a = ap.parse_args()
q = sqlite3.connect(a.db)
S = dict(q.execute("select id,value from StringIds"))
types = {r[0]: S.get(r[2]) for r in q.execute("select * from GENERIC_EVENT_TYPES")}
F = collections.defaultdict(dict)
for t, i, n in q.execute("select typeId,fieldIdx,fieldNameId from GENERIC_EVENT_TYPE_FIELDS"):
    F[t][i] = S.get(n)
cnt = collections.Counter(t for (t,) in q.execute("select typeId from GENERIC_EVENTS"))
print("diagnostics:", [t[:150] for (t,) in q.execute("select text from DIAGNOSTIC_EVENT")
                       if t and any(w in t.lower() for w in ("ftrace", "probe", "fail", "error"))])
for t, n in types.items():
    if not n or ":" not in n:
        continue
    rows = collections.defaultdict(dict)
    for gid, i, iv, uv in q.execute("select d.genericEventId,d.fieldIdx,d.intVal,d.uintVal from GENERIC_EVENT_DATA d "
                                     "join GENERIC_EVENTS e using(genericEventId) where e.typeId=?", (t,)):
        rows[gid][F[t][i]] = iv if iv is not None else uv
    v = list(rows.values())
    print(f"{n}: {cnt[t]} events; fields {[f for f in F[t].values() if not f.startswith('common_')]}")
    for r in v[:a.examples]:
        print("   ", {k: (hex(x) if isinstance(x, int) and x > 1 << 32 else x) for k, x in r.items() if not k.startswith("common_")})
    if v and "size" in v[0]:
        print("    size:", collections.Counter(r.get("size") for r in v).most_common(3))
