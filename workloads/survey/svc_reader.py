#!/usr/bin/env python3
"""svc_reader.py — a long-running GDS reader standing in for a service: KvikIO reads to GPU memory in a loop for
--seconds, each round 20 x 1 MiB (GDS) + 200 x 3 KiB (below KvikIO's 16 KiB threshold, POSIX). Prints its pid at start
and the totals at the end, so a tracer can be started and stopped while it runs (E34)."""
import argparse, os, time
os.environ.setdefault("KVIKIO_GDS_THRESHOLD", "16384")
import cupy, kvikio

ap = argparse.ArgumentParser()
ap.add_argument("--path", default="/mnt/nvme1/gdstrace-smoke/ovh.dat")
ap.add_argument("--seconds", type=float, default=60)
a = ap.parse_args()
big = cupy.empty(1 << 20, dtype=cupy.uint8); small = cupy.empty(3072, dtype=cupy.uint8)
f = kvikio.CuFile(a.path, "r")
print("SVC_PID", os.getpid(), flush=True)
t0 = time.monotonic(); rounds = nbig = nsmall = 0; r = 0
while time.monotonic() - t0 < a.seconds:
    for i in range(20):
        f.read(big, file_offset=((r * 20 + i) % 1000) << 20); nbig += 1
    for i in range(200):
        f.read(small, file_offset=(1 << 30) + ((r * 200 + i) % 100000) * 10007); nsmall += 1
    rounds += 1; r += 1; time.sleep(0.05)
f.close()
print("SVC_DONE rounds", rounds, "big", nbig, "small", nsmall, "s", round(time.monotonic() - t0, 1), flush=True)
