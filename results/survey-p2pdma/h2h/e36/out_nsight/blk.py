#!/usr/bin/env python3
# usage: blk.py REPORT.sqlite [MAJ MIN] -- summarize ftrace block_rq_issue/complete for one device
import sqlite3, sys, collections, struct
c = sqlite3.connect(sys.argv[1]); maj, mn = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 3 else (259, 0)
dev = (maj << 20) | mn
tn = {t: n for t, n in c.execute("select t.typeId, s.value from GENERIC_EVENT_TYPES t join StringIds s on s.id=t.nameId")}
ev = collections.defaultdict(dict)
for eid, ts, ty in c.execute("select genericEventId, timestamp, typeId from GENERIC_EVENTS"): ev[eid] = {"ts": ts, "ty": tn.get(ty, ty)}
for eid, idx, iv, uv in c.execute("select genericEventId, fieldIdx, intVal, uintVal from GENERIC_EVENT_DATA where fieldIdx in (4,5,6,7,9)"):
    ev[eid][idx] = iv if iv is not None else uv
iss = [e for e in ev.values() if e.get(4) == dev and "issue" in str(e["ty"])]
cmp_ = [e for e in ev.values() if e.get(4) == dev and "complete" in str(e["ty"])]
def rw(e):
    v = e.get(9) or 0
    try: return struct.pack("<q", v).split(b"\0")[0].decode()
    except Exception: return "?"
print("types", collections.Counter(e["ty"] for e in ev.values()))
print(f"dev {maj}:{mn} issue={len(iss)} complete={len(cmp_)}")
if not iss: sys.exit()
sz = collections.Counter((rw(e), e[6] * 512) for e in iss)
for (k, s), n in sz.most_common(12): print(f"  {k:5s} {s/1024:9.1f} KiB x{n}")
by = collections.defaultdict(int)
for e in iss: by[rw(e)[:1]] += e[6] * 512
t0 = min(e["ts"] for e in iss); t1 = max(e["ts"] for e in cmp_) if cmp_ else max(e["ts"] for e in iss)
print("bytes by dir (MiB):", {k: round(v / 2**20, 1) for k, v in by.items()}, f"span {(t1-t0)/1e6:.1f} ms",
      f"=> {sum(by.values())/((t1-t0)/1e9)/1e9:.2f} GB/s over span")
pend = {}; lat = []; qd = 0; qds = []; prev = None; area = 0
for t, kind, e in sorted([(e["ts"], 1, e) for e in iss] + [(e["ts"], -1, e) for e in cmp_], key=lambda x: x[0]):
    if prev is not None: area += qd * (t - prev)
    prev = t
    key = (e[5], e[6])
    if kind == 1: pend[key] = t; qd += 1
    elif key in pend: lat.append(t - pend.pop(key)); qd = max(0, qd - 1)
    qds.append(qd)
lat.sort()
if lat: print(f"latency us: n={len(lat)} p50={lat[len(lat)//2]/1e3:.0f} p90={lat[int(len(lat)*.9)]/1e3:.0f} max={lat[-1]/1e3:.0f}")
print(f"queue depth: max={max(qds)} time-avg={area/(t1-t0):.2f}")
# busy time: union of [issue,complete] intervals
print(f"first issue {(t0)/1e9:.3f}s last complete {t1/1e9:.3f}s (session time)")
bins = collections.defaultdict(lambda: [0, 0])
for e in iss: b = int((e["ts"] - t0) // 100_000_000); bins[b][0] += e[6] * 512; bins[b][1] += 1
busy = [b for b, v in bins.items() if v[0] > 1 << 20]
print("timeline (100ms bins, from first issue): " + " ".join(f"{b}:{v[0]/1e8:.2f}GB/s/{v[1]}rq" for b, v in sorted(bins.items())))
if busy:
    bt = sum(bins[b][0] for b in busy); print(f"busy bins={len(busy)} -> {bt/(len(busy)*0.1)/1e9:.2f} GB/s avg in busy bins")
