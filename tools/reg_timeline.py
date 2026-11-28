#!/usr/bin/env python3
"""reg_timeline.py — buffer registration against reads, from one traced run.

For each cuFileBufRegister range: when it was registered and on which thread, and when the cuFile reads
whose buffer lies inside it ran. Then the time between the first and last read with no read in flight,
and how many reads overlap each registration. Shows how much of the registration cost sits on the
critical path of a load. Needs a tracer whose cuFile plugin records buffer addresses (cufile plugin
with buf capture). Thread ids are the trace's "pid" field (see op_table.py).

Usage: reg_timeline.py TRACE
"""
from __future__ import annotations

import gzip, json, sys


def load(path):
    ev = []
    with gzip.open(path, "rt", errors="replace") as f:
        for ln in f:
            ln = ln.strip().rstrip(",")
            if ln[:1] == "{":
                try:
                    ev.append(json.loads(ln))
                except ValueError:
                    pass
    return ev


ev = load(sys.argv[1])
regs = sorted([e for e in ev if e.get("name") == "cuFileBufRegister" and e.get("args", {}).get("buf")],
              key=lambda e: e["ts"])
ops = sorted([e for e in ev if e.get("name") in ("cuFileRead", "cuFileReadAsync")], key=lambda e: e["ts"])
if not ops:
    sys.exit("no cuFile reads in trace")
t0 = min(e["ts"] for e in regs + ops)


def ms(t):
    return round((t - t0) / 1000, 1)


# A read belongs to the latest registration of its address made before the read started (loaders
# free and reuse device buffers, so the same address range can be registered more than once).
owner = {}
for j, o in enumerate(ops):
    if o["args"].get("buf") is None:
        continue
    ob = int(o["args"]["buf"])
    best = None
    for i, r in enumerate(regs):
        b, n = int(r["args"]["buf"]), int(r["args"]["size"])
        if b <= ob < b + n and r["ts"] <= o["ts"] and (best is None or r["ts"] > regs[best]["ts"]):
            best = i
    owner[j] = best

out = dict(registrations=[], reads=len(ops))
for i, r in enumerate(regs):
    b, n = int(r["args"]["buf"]), int(r["args"]["size"])
    mine = [o for j, o in enumerate(ops) if owner.get(j) == i]
    ov = [o for o in ops if o["ts"] < r["ts"] + r["dur"] and o["ts"] + o["dur"] > r["ts"]]
    out["registrations"].append(dict(
        range=i + 1, bytes=n, thread=r.get("pid"), register_ms=[ms(r["ts"]), ms(r["ts"] + r["dur"])],
        register_dur_ms=round(r["dur"] / 1000, 1), reads=len(mine),
        reads_ms=[ms(min(o["ts"] for o in mine)), ms(max(o["ts"] + o["dur"] for o in mine))] if mine else None,
        reads_overlapping_registration=len(ov)))
iv = sorted((o["ts"], o["ts"] + o["dur"]) for o in ops)
idle, end, gaps = 0, iv[0][1], []
for s, e in iv[1:]:
    if s > end:
        idle += s - end
        gaps.append([ms(end), round((s - end) / 1000, 1)])
    end = max(end, e)
out["read_span_ms"] = round((iv[-1][1] - iv[0][0]) / 1000, 1)
out["first_read_ms"] = ms(iv[0][0])
out["no_read_in_flight_ms"] = round(idle / 1000, 1)
out["gaps_over_1ms"] = [g for g in gaps if g[1] > 1]
out["register_total_ms"] = round(sum(r["dur"] for r in regs) / 1000, 1)

# Read rate while a registration runs vs while none does, over the read span. Each read's bytes are
# spread evenly over its duration.
def overlap(a0, a1, b0, b1):
    return max(0, min(a1, b1) - max(a0, b0))


rwin = [(r["ts"], r["ts"] + r["dur"]) for r in regs]
span0, span1 = iv[0][0], iv[-1][1]
t_reg = sum(overlap(a, b, span0, span1) for a, b in rwin)
by_reg = by_free = 0.0
for o in ops:
    a, b, n = o["ts"], o["ts"] + max(o["dur"], 1), int(o["args"].get("size", 0))
    inside = sum(overlap(a, b, x, y) for x, y in rwin) / (b - a)
    by_reg += n * inside
    by_free += n * (1 - inside)
t_free = (span1 - span0) - t_reg
out["read_GiB_s_during_registration"] = round(by_reg / (t_reg / 1e6) / 2**30, 3) if t_reg else None
out["read_GiB_s_otherwise"] = round(by_free / (t_free / 1e6) / 2**30, 3) if t_free else None
out["registration_ms_inside_read_span"] = round(t_reg / 1000, 1)
print(json.dumps(out, indent=1))
