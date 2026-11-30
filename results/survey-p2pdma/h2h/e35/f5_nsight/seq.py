import sqlite3, sys, collections
db = sqlite3.connect(sys.argv[1])
ev = [(s, "R", e) for s, e in db.execute("select start,\"end\" from NVTX_EVENTS where text=\"cuFileRead\"")]
ev += [(s, "M", e) for s, e in db.execute("select r.start,r.\"end\" from CUPTI_ACTIVITY_KIND_RUNTIME r join StringIds s on s.id=r.nameId where s.value like \"cudaMemcpy%\"")]
ev.sort(); runs = collections.Counter(); n = 0; gaps = 0; prev_end = None
for s, k, e in ev:
    if prev_end is not None: gaps += max(0, s - prev_end)
    prev_end = e
    if k == "R": runs[n] += 1; n = 0
    else: n += 1
runs[n] += 1
print("memcpys-between-cuFileReads histogram:", sorted(runs.items())[:12]); print("main-thread time outside cuFileRead/cudaMemcpy (s):", gaps/1e9, "window (s):", (ev[-1][2]-ev[0][0])/1e9)
