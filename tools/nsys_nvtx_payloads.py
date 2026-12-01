#!/usr/bin/env python3
"""nsys_nvtx_payloads.py — do the NVTX ranges in an Nsight Systems report carry payloads (arguments)?

Prints the NVTX payload schemas and their fields, and for each range name matching --match (default: cuFile, cufile,
nvfs, kvikio pread) one example of whatever payload columns are set, plus how many ranges carry any payload.
Usage: nsys_nvtx_payloads.py REPORT.sqlite [--match SUBSTR ...]
"""
import argparse, collections, sqlite3

ap = argparse.ArgumentParser()
ap.add_argument("db")
ap.add_argument("--match", nargs="*", default=["cuFile", "cufile", "nvfs", "pread"])
a = ap.parse_args()
q = sqlite3.connect(a.db)
S = dict(q.execute("select id,value from StringIds"))
cols = [r[1] for r in q.execute("pragma table_info(NVTX_EVENTS)")]
print("NVTX_EVENTS columns:", cols)
for t in ("NVTX_PAYLOAD_SCHEMAS", "NVTX_PAYLOAD_SCHEMA_ENTRIES"):
    tc = [r[1] for r in q.execute(f"pragma table_info({t})")]
    print(t, tc)
    for r in q.execute(f"select * from {t}"):
        print("   ", tuple(S.get(v, v) if isinstance(v, int) and ("name" in c.lower() or c.endswith("Id")) and v in S else v
                           for c, v in zip(tc, r)))
skip = {"start", "end", "eventType", "rangeId", "category", "color", "text", "globalTid", "endGlobalTid", "textId",
        "domainId", "uint64Value" if False else ""}
pc = [c for c in cols if c not in skip]
rows = q.execute("select text,textId," + ",".join(pc) + " from NVTX_EVENTS").fetchall()
seen = collections.Counter(); with_payload = collections.Counter(); total = collections.Counter()
for r in rows:
    n = r[0] or S.get(r[1], "?")
    vals = {c: v for c, v in zip(pc, r[2:]) if v is not None}
    total[n] += 1
    if vals:
        with_payload[n] += 1
    if vals and seen[n] < 1 and any(m in n for m in a.match):
        seen[n] += 1
        print("example:", n[:60], {k: (v[:80] if isinstance(v, (bytes, str)) else v) for k, v in vals.items()})
print("ranges with any payload column set, by name (matching):")
for n, c in total.most_common():
    if any(m in n for m in a.match):
        print(f"   {n[:70]:70s} {with_payload[n]}/{c}")
