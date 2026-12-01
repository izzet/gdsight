#!/usr/bin/env python3
"""kstack_leaf.py BPFTRACE_OUT [N] — sum bpftrace @k[kstack] counts by leaf function and by any-frame function.

Reads the text bpftrace prints for a map keyed by kstack (as reg_profile.bt writes) and prints the top N leaf
functions and the top N functions anywhere in the stack, as shares of all samples. Standard library only.
"""
import collections, re, sys

text = open(sys.argv[1], errors="replace").read()
n = int(sys.argv[2]) if len(sys.argv) > 2 else 15
leaf, anyf, total = collections.Counter(), collections.Counter(), 0
for m in re.finditer(r"@k\[\n(.*?)\]: (\d+)", text, re.S):
    frames = [re.sub(r"\+\d+$", "", f.strip()) for f in m.group(1).strip().splitlines() if f.strip()]
    c = int(m.group(2)); total += c
    if frames:
        leaf[frames[0]] += c
    for f in set(frames):
        anyf[f] += c
print(f"samples {total}")
print("leaf:", ", ".join(f"{f} {100 * c / total:.1f}%" for f, c in leaf.most_common(n)))
print("any frame:", ", ".join(f"{f} {100 * c / total:.1f}%" for f, c in anyf.most_common(n)))
