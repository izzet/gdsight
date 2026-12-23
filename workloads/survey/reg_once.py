#!/usr/bin/env python3
"""reg_once.py — start cuFile, then register one --gib GiB device buffer through KvikIO, after a marker.

Prints REG_START/REG_END (CLOCK_MONOTONIC) around kvikio.memory_register so a profiler can window it.
"""
import argparse, os, time
ap = argparse.ArgumentParser(); ap.add_argument("--gib", type=float, default=4.0)
ap.add_argument("--file", default="/mnt/nvme1/gdstrace-smoke/test.dat"); a = ap.parse_args()
import cupy, kvikio
b = cupy.empty(int(a.gib * 2**30), dtype=cupy.uint8); cupy.cuda.runtime.deviceSynchronize()
kvikio.CuFile(a.file, "r").close()          # start the cuFile driver first
time.sleep(0.3)
t0 = time.monotonic(); print("REG_START", t0, flush=True)
kvikio.memory_register(b)
t1 = time.monotonic(); print("REG_END", t1, "dur_s", round(t1 - t0, 3), flush=True)
kvikio.memory_deregister(b)
