#!/usr/bin/env python3
# usage: phase.py REPORT.sqlite PATTERN... -- first start / last end / count / sum for NVTX ranges matching each LIKE pattern
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
for p in sys.argv[2:]:
    r = c.execute("""select count(*), min(n.start), max(n."end"), sum(n."end"-n.start), count(distinct n.globalTid)
      from NVTX_EVENTS n left join StringIds s on s.id=n.textId where coalesce(n.text, s.value) like ?""", (p,)).fetchone()
    if r[0]: print(f"{p[:60]:60s} n={r[0]} first={r[1]/1e9:.4f}s last_end={r[2]/1e9:.4f}s span={(r[2]-r[1])/1e6:.1f}ms sum={r[3]/1e6:.1f}ms threads={r[4]}")
    else: print(p, "none")
