#!/usr/bin/env python3
"""hicache_pause.py — in a traced SGLang HiCache run (sgl_kv.py, NIXL storage tier): the write-through bursts
(one per prompt), the gap before the last one, when round 2's first storage read starts, and whether any cuFile
call or NVMe command ran in that gap. Usage: hicache_pause.py TRACE [TRACE ...]"""
import gzip, json, sys

for path in sys.argv[1:]:
    ev = []
    for ln in gzip.open(path, "rt", errors="replace"):
        ln = ln.strip().rstrip(",")
        if ln.startswith('{"id'):
            try:
                ev.append(json.loads(ln))
            except ValueError:
                pass
    t0 = min(e["ts"] for e in ev if "ts" in e); S = lambda t: (t - t0) / 1e6
    w = sorted((e for e in ev if e.get("name") == "cuFileWrite"), key=lambda e: e["ts"])
    r = sorted((e for e in ev if e.get("name") == "cuFileRead"), key=lambda e: e["ts"])
    bursts = [[w[0]]]
    for e in w[1:]:
        (bursts[-1].append(e) if e["ts"] - bursts[-1][-1]["ts"] <= 50e3 else bursts.append([e]))
    starts = [b[0]["ts"] for b in bursts]
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    big = max(range(len(gaps)), key=lambda i: gaps[i]); g0 = bursts[big][-1]["ts"] + bursts[big][-1]["dur"]; g1 = starts[big + 1]
    inside = [e for e in ev if g0 < e.get("ts", 0) < g1]
    cf = sum(1 for e in inside if str(e.get("name", "")).startswith("cuFile"))
    nv = sum(1 for e in inside if e.get("name") == "nvme_setup_cmd")
    print(f"{path}: {len(bursts)} write bursts, usual spacing {sorted(gaps)[len(gaps) // 2] / 1e3:.0f} ms; "
          f"longest gap {gaps[big] / 1e6:.2f} s before burst {big + 2} (+{S(g1):.2f} s); first read +{S(r[0]['ts']):.2f} s; "
          f"in the gap: {cf} cuFile calls, {nv} NVMe commands (last at +{S(max([e['ts'] for e in inside if e.get('name') == 'nvme_setup_cmd'] or [g0])):.2f} s)")
