import sqlite3, sys, collections, statistics as st
c = sqlite3.connect(sys.argv[1]); q = lambda s, a=(): c.execute(s, a).fetchall()
DEV = (259 << 20) | 0  # nvme1n1 259:0 in kernel dev_t encoding
sid = dict(q("select value,id from StringIds"))
calls = collections.defaultdict(list)
for n, rv, s, e, t in q("select s.value,o.returnValue,o.start,o.\"end\",o.globalTid&16777215 from OSRT_API o join StringIds s on s.id=o.nameId where s.value in ('pread','pread64')"):
    calls[f"{n} ret={rv}"].append((s, e, t))
ev = collections.defaultdict(dict)
for gid, ts, tname, idx, v in q("""select g.genericEventId,g.timestamp,t.typeId,d.fieldIdx,coalesce(d.uintVal,d.intVal)
  from GENERIC_EVENTS g join GENERIC_EVENT_TYPES t on g.typeId=t.typeId join GENERIC_EVENT_DATA d using(genericEventId)
  where d.fieldIdx in (3,4,5,6)"""):
    ev[gid].update(ts=ts, typ=tname, **{ {3:"pid",4:"dev",5:"sec",6:"nr"}[idx]: v })
ISS = 281496451548484
iss = sorted((e for e in ev.values() if e["typ"] == ISS and e["dev"] == DEV and e["nr"]), key=lambda e: e["ts"])
cmp_ = collections.defaultdict(list)
for e in sorted((e for e in ev.values() if e["typ"] != ISS and e["dev"] == DEV and e["nr"]), key=lambda e: e["ts"]):
    cmp_[e["sec"]].append(e["ts"])
idx = collections.defaultdict(list)
for k, L in calls.items():
    for s, e, t in L: idx[t].append((s, e, k))
res = collections.defaultdict(lambda: {"n": 0, "bytes": 0, "lat": [], "sz": collections.Counter()})
for e in iss:
    k = next((k for s, en, k in idx.get(e["pid"], []) if s <= e["ts"] <= en), "unattributed(pid %d)" % e["pid"])
    r = res[k]; r["n"] += 1; r["bytes"] += e["nr"] * 512; r["sz"][e["nr"] * 512 // 1024] += 1
    done = [t for t in cmp_.get(e["sec"], []) if t >= e["ts"]]
    if done: r["lat"].append((done[0] - e["ts"]) / 1e3); cmp_[e["sec"]].remove(done[0])
print("== block requests on nvme1n1 attributed to the enclosing syscall on the issuing thread")
for k, r in res.items():
    L = r["lat"]; print(f"{k}: reqs={r['n']} dev_bytes={r['bytes']} ({r['bytes']/2**20:.2f} MiB) sizes_KiB={dict(r['sz'].most_common(6))} "
          f"dev_lat_us mean={st.mean(L) if L else 0:.1f} med={st.median(L) if L else 0:.1f} max={max(L) if L else 0:.1f}")
print("== syscalls (OSRT) and bytes returned (OSRT file access)")
for k, L in calls.items():
    d = [(e - s) / 1e3 for s, e, t in L]; print(f"{k}: calls={len(L)} mean_us={st.mean(d):.1f} med_us={st.median(d):.1f} sum_ms={sum(d)/1e3:.1f}")
print(q("""select o.nameId=?, count(*), sum(f.bytesProcessed) from OSRT_FILE_ACCESS_EVENTS f join OSRT_FILE_ACCESS_DESCRIPTORS d using(fileAccessId)
  join OSRT_API o on o.argumentsId=f.apiCallId where d.filePath like '%ovh.dat' and f.eventType=3 group by 1""", (sid.get("pread64",-1),)))
print("== per-op NVTX ranges (kvikio/cuFile) and CUDA copies nested in them")
for nm in ["libkvikio:std::size_t kvikio::detail::posix_device_read(int, const void*, std::size_t, std::size_t, std::size_t, int)", ":cuFileRead"]:
    tid = [i for v, i in sid.items() if v == nm.split(":", 1)[1] or v == nm]
    R = q("select start,\"end\",globalTid from NVTX_EVENTS where textId in (%s) or text=?" % ",".join(map(str, tid or [-1])), (nm.split(":", 1)[1],))
    d = [(e - s) / 1e3 for s, e, g in R]
    if not d: continue
    cp = q("""select m.copyKind, count(*), sum(m.bytes) from CUPTI_ACTIVITY_KIND_MEMCPY m join CUPTI_ACTIVITY_KIND_RUNTIME r using(correlationId)
      join NVTX_EVENTS n on n.globalTid=r.globalTid and r.start between n.start and n."end"
      where n.textId in (%s) or n.text=? group by 1""" % ",".join(map(str, tid or [-1])), (nm.split(":", 1)[1],))
    print(f"{nm[-40:]}: n={len(R)} mean_us={st.mean(d):.1f} med_us={st.median(d):.1f} p95_us={sorted(d)[int(.95*len(d))]:.1f} sum_thread_ms={sum(d)/1e3:.1f} copies(kind,n,bytes)={cp}")
print("copyKind enum:", q("select * from ENUM_CUDA_MEMCPY_OPER where id in (1,8,10)"))
