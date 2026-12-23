#!/usr/bin/env python3
# usage: inside.py REPORT.sqlite NVTX_LIKE -- OSRT/CUDA/NVTX time inside the longest NVTX range matching pattern
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
s, e = c.execute("""select n.start,n."end" from NVTX_EVENTS n left join StringIds s on s.id=n.textId
  where coalesce(n.text,s.value) like ? order by (n."end"-n.start) desc limit 1""", (sys.argv[2],)).fetchone()
print("range", sys.argv[2], f"{(e-s)/1e6:.1f} ms")
for tab, col in (("OSRT_API", "nameId"), ("CUPTI_ACTIVITY_KIND_RUNTIME", "nameId")):
    for r in c.execute(f"""select s.value, count(*), sum(min(o."end",?)-max(o.start,?))/1e6 from {tab} o join StringIds s on s.id=o.{col}
        where o.start<? and o."end">? group by 1 order by 3 desc limit 6""", (e, s, e, s)):
        print(f"  {tab[:12]:12s} {r[0][:60]:60s} n={r[1]} {r[2]:.1f} ms")
for r in c.execute("""select coalesce(n.text,s2.value), count(*), sum(n."end"-n.start)/1e6 from NVTX_EVENTS n left join StringIds s2 on s2.id=n.textId
    where n.start>=? and n."end"<=? group by 1 order by 3 desc limit 6""", (s, e)):
    print(f"  NVTX {str(r[0])[:70]:70s} n={r[1]} {r[2]:.1f} ms")
