#!/usr/bin/env python3
"""write_timeline.py — for stream-async writes (cuFileWriteAsync), when each was enqueued and when the
device actually wrote, from one traced run.

Reports: enqueue call durations; NVMe write commands per 100 ms bin; how much of the store span the
device was writing (any write command issued in the bin); gaps between consecutive enqueues; and, per
enqueue, the delay until the first NVMe write command at the chunk's file range (address basis: FIEMAP of
FILE maps write sectors to file offsets). Usage: write_timeline.py TRACE FILE
"""
from __future__ import annotations

import bisect, collections, gzip, json, re, subprocess, sys

T, F = sys.argv[1], sys.argv[2]
ev = []
with gzip.open(T, "rt", errors="replace") as f:
    for ln in f:
        ln = ln.strip().rstrip(",")
        if ln[:1] == "{":
            try:
                ev.append(json.loads(ln))
            except ValueError:
                pass
ops = sorted([e for e in ev if e.get("name") == "cuFileWriteAsync"], key=lambda e: e["ts"])
nv = sorted([e for e in ev if e.get("name") == "nvme_setup_cmd" and int(e["args"].get("op", 0)) == 1], key=lambda e: e["ts"])
EXT = re.compile(r'^\s*\d+:\s+(\d+)\.\.\s+\d+:\s+(\d+)\.\.\s+\d+:\s+(\d+):')
ext = sorted((int(m.group(2)), int(m.group(1)), int(m.group(3)))
             for m in (EXT.match(l) for l in subprocess.run(["filefrag", "-v", F], capture_output=True, text=True).stdout.splitlines()) if m)
starts = [x[0] for x in ext]


def foff(sector):
    pb = sector * 512 // 4096
    i = bisect.bisect_right(starts, pb) - 1
    if i < 0 or pb >= ext[i][0] + ext[i][2]:
        return None
    return (ext[i][1] + pb - ext[i][0]) * 4096


wcmd = [(e["ts"], foff(int(e["args"]["sector"])), int(e["args"].get("size", 0))) for e in nv]
wcmd = [w for w in wcmd if w[1] is not None]
t0, t1 = ops[0]["ts"], max(ops[-1]["ts"] + ops[-1]["dur"], wcmd[-1][0] if wcmd else 0)
bins = collections.Counter(int((w[0] - t0) // 100000) for w in wcmd)
nb = int((t1 - t0) // 100000) + 1
busy = sum(1 for i in range(nb) if bins.get(i))
delay = []
by_off = sorted(wcmd, key=lambda w: w[1]); offs = [w[1] for w in by_off]
for o in ops:
    lo, hi = int(o["args"]["offset"]), int(o["args"]["offset"]) + int(o["args"]["size"])
    i = bisect.bisect_left(offs, lo); first = None
    while i < len(by_off) and offs[i] < hi:
        if by_off[i][0] >= o["ts"] and (first is None or by_off[i][0] < first):
            first = by_off[i][0]
        i += 1
    if first is not None:
        delay.append((first - o["ts"]) / 1000)
gaps = [(b["ts"] - (a["ts"] + a["dur"])) / 1000 for a, b in zip(ops, ops[1:])]
q = lambda xs, p: sorted(xs)[min(len(xs) - 1, int(p * (len(xs) - 1)))] if xs else None
print(json.dumps(dict(
    writes=len(ops), MiB=round(sum(int(o["args"]["size"]) for o in ops) / 2**20, 1),
    store_span_s=round((t1 - t0) / 1e6, 2), device_writing_share=round(busy / nb, 3),
    write_cmds_in_file=len(wcmd), enqueue_ms_p50=q([o["dur"] / 1000 for o in ops], .5),
    enqueue_ms_p90=q([o["dur"] / 1000 for o in ops], .9), enqueue_total_s=round(sum(o["dur"] for o in ops) / 1e6, 2),
    gap_between_enqueues_ms_p50=q(gaps, .5), gap_ms_p90=q(gaps, .9), gaps_total_s=round(sum(max(g, 0) for g in gaps) / 1000, 2),
    enqueue_to_first_write_ms_p50=q(delay, .5), p90=q(delay, .9),
    enqueue_threads=len({o.get("pid") for o in ops}),
    mib_per_100ms_bin_top=collections.Counter(round(bins.get(i, 0)) for i in range(nb)).most_common(5)), indent=1))
