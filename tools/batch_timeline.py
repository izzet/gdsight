#!/usr/bin/env python3
"""batch_timeline.py — per cuFileBatchIOSubmit: when its NVMe commands reached the drive, from one trace.

For each submit: the submit call's duration, how many NVMe commands followed before the next submit, when
the first and last were issued relative to the submit, the median gap between consecutive commands, the
threads that issued them, and when the last batchdone event came. A long, evenly spaced issue window means
the entries were issued one at a time with work in between; a short one means they went out together.
Usage: batch_timeline.py TRACE [--size BYTES]   (--size keeps only NVMe commands of that size)
"""
import argparse, gzip, json, statistics

ap = argparse.ArgumentParser(); ap.add_argument("trace"); ap.add_argument("--size", type=int); a = ap.parse_args()
ev = []
for ln in gzip.open(a.trace, "rt", errors="replace"):
    ln = ln.strip().rstrip(",")
    if ln.startswith('{"id'):
        try:
            ev.append(json.loads(ln))
        except ValueError:
            pass
pick = lambda n: sorted((e for e in ev if e.get("name") == n), key=lambda e: e["ts"])
subs, done = pick("cuFileBatchIOSubmit"), pick("batchdone")
cmds = [e for e in pick("nvme_setup_cmd") if a.size is None or e["args"].get("size") == a.size]
for i, s in enumerate(subs):
    t0 = s["ts"]; t1 = subs[i + 1]["ts"] if i + 1 < len(subs) else float("inf")
    c = [e for e in cmds if t0 <= e["ts"] < t1]; d = [e["ts"] for e in done if t0 <= e["ts"] < t1]
    if not c:
        print(f"batch {i + 1}: no commands"); continue
    ts = [e["ts"] for e in c]; gaps = [b - x for x, b in zip(ts, ts[1:])] or [0]
    print(f"batch {i + 1}: submit {s.get('dur', 0)} us, {len(c)} cmds issued +{(ts[0] - t0) / 1e3:.2f} .. "
          f"+{(ts[-1] - t0) / 1e3:.2f} ms, median gap {statistics.median(gaps):.0f} us, "
          f"threads {len({e.get('pid') for e in c})}, last done +{((d[-1] if d else ts[-1]) - t0) / 1e3:.2f} ms")
