import sqlite3, sys, collections, struct
db = sqlite3.connect(sys.argv[1]); dev = int(sys.argv[2])
s = lambda v: struct.pack("<Q", v).split(b"\0")[0].decode(errors="replace")
rows = db.execute("select e.timestamp, max(case when d.fieldIdx=4 then d.uintVal end), max(case when d.fieldIdx=7 then d.uintVal end), max(case when d.fieldIdx=9 then d.uintVal end), max(case when d.fieldIdx=10 then d.uintVal end) from GENERIC_EVENTS e join GENERIC_EVENT_DATA d using(genericEventId) where e.typeId=281496451548484 group by e.genericEventId").fetchall()
c = collections.Counter(); tot = collections.Counter(); ts = []
for t, dv, b, rw, cm in rows:
    if dv != dev: continue
    c[(s(rw), s(cm), b)] += 1; tot[(s(rw), s(cm))] += b; ts.append(t)
for k, v in c.most_common(12): print(k, v)
print("bytes by rwbs/comm:", dict(tot), "first/last issue (s):", min(ts)/1e9, max(ts)/1e9)
