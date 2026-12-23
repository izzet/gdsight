#!/usr/bin/env python3
"""reg_stall_summary.py READER.json [REGISTER.json] — reader throughput during vs outside registrations."""
import json, sys
r = json.load(open(sys.argv[1]))
regs = r["registrations"] + (json.load(open(sys.argv[2]))["registrations"] if len(sys.argv) > 2 else [])
inside = lambda t: any(a <= t - 0.05 <= b for a, b in regs)
din = [g for t, g in r["samples"] if inside(t)]
dout = [g for t, g in r["samples"] if not inside(t)]
mean = lambda x: round(sum(x) / len(x), 3) if x else None
print(json.dumps(dict(registrations_s=[round(b - a, 3) for a, b in regs],
                      reader_GiB_s_during_registration=mean(din), samples_during=len(din),
                      reader_GiB_s_otherwise=mean(dout), samples_otherwise=len(dout))))
