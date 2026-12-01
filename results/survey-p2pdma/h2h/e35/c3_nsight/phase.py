import sqlite3, sys, collections
c = sqlite3.connect(sys.argv[1]); q = lambda s, a=(): c.execute(s, a).fetchall()
S = lambda i: q("select value from StringIds where id=?", (i,))[0][0] if i is not None else None
nv = [(s, e, g, t or S(ti)) for s, e, g, t, ti in q("select start,\"end\",globalTid,text,textId from NVTX_EVENTS where eventType=59 and \"end\" is not null")]
t0 = min(s for s, e, g, n in nv)
def show(pat, k=3):
    for s, e, g, n in [x for x in nv if pat in x[3]][:k]: print(f"  {n[:70]:70s} start=+{(s-t0)/1e6:8.1f}ms dur={(e-s)/1e6:8.1f}ms tid={g&16777215}")
for p in ["FileHandle::FileHandle", "CompatModeManager", "register_handle", "defaults::defaults", "FileHandle::close"]: show(p, 2)
rd = [x for x in nv if "FileHandle::pread" in x[3]]
a, b = min(x[0] for x in rd), max(x[1] for x in rd)
print(f"read phase (first pread start .. last pread end): +{(a-t0)/1e6:.1f}ms .. +{(b-t0)/1e6:.1f}ms = {(b-a)/1e6:.1f} ms")
reg = [x for x in nv if "register_handle" in x[3]][0]
print("CUDA driver API inside register_handle window (any thread):")
for n, k, d in q("""select s.value,count(*),sum(r."end"-r.start) from CUPTI_ACTIVITY_KIND_RUNTIME r join StringIds s on s.id=r.nameId
   where r.start>=? and r."end"<=? group by 1 order by 3 desc limit 6""", (reg[0], reg[1])): print(f"  {n:28s} n={k:4d} {d/1e6:8.1f} ms")
print("OSRT on the registering thread inside register_handle window:")
for n, k, d in q("""select s.value,count(*),sum(o."end"-o.start) from OSRT_API o join StringIds s on s.id=o.nameId
   where o.globalTid=? and o.start>=? and o."end"<=? group by 1 order by 3 desc limit 6""", (reg[2], reg[0], reg[1])): print(f"  {n:28s} n={k:4d} {d/1e6:8.1f} ms")
