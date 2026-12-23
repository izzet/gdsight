#!/usr/bin/env python3
# usage: big.py REPORT.sqlite MIN_MS -- timeline of long CUDA API / NVTX / memcpy events (session seconds)
import sqlite3, sys
c = sqlite3.connect(sys.argv[1]); m = float(sys.argv[2]) * 1e6
rows = []
for r in c.execute('select s.value, o.start, o."end", o.globalTid % 16777216 from CUPTI_ACTIVITY_KIND_RUNTIME o join StringIds s on s.id=o.nameId where o."end"-o.start>?', (m,)):
    rows.append(("api", *r))
for r in c.execute('select coalesce(n.text,s.value), n.start, n."end", n.globalTid % 16777216 from NVTX_EVENTS n left join StringIds s on s.id=n.textId where n."end"-n.start>? and coalesce(n.text,s.value) not like ?', (m, ":cuFileRead")):
    rows.append(("nvtx", *r))
for r in c.execute('select "memcpy kind=" || copyKind || " bytes=" || bytes, start, "end", streamId from CUPTI_ACTIVITY_KIND_MEMCPY where "end"-start>?', (m,)):
    rows.append(("gpu", *r))
for k, n, s, e, t in sorted(rows, key=lambda x: x[2]):
    print(f"{s/1e9:8.3f}-{e/1e9:8.3f} {(e-s)/1e6:8.1f}ms {k:4s} tid/str={t:<8d} {str(n)[:80]}")
