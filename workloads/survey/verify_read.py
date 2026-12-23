#!/usr/bin/env python3
"""verify_read.py — read a file region through GDS into a registered GPU buffer and compare it with a
plain CPU read of the same bytes. Prints the registration time, GDS read rate and whether they match.
"""
import argparse, hashlib, json, os, time

ap = argparse.ArgumentParser()
ap.add_argument("--file", default="/mnt/nvme1/gdsight-survey/ckpt7b/model-00001-of-00004.safetensors")
ap.add_argument("--gib", type=float, default=2.0)
ap.add_argument("--offset", type=int, default=1 << 20)
a = ap.parse_args()
import cupy, kvikio  # noqa: E402

n = int(a.gib * 2**30)
buf = cupy.empty(n, dtype=cupy.uint8); cupy.cuda.runtime.deviceSynchronize()
f = kvikio.CuFile(a.file, "r")
t = time.perf_counter(); kvikio.memory_register(buf); reg = time.perf_counter() - t
t = time.perf_counter(); got = f.pread(buf, n, a.offset).get(); cupy.cuda.runtime.deviceSynchronize(); rd = time.perf_counter() - t
gpu = hashlib.sha256(cupy.asnumpy(buf[:got]).tobytes()).hexdigest()
with open(a.file, "rb") as h:
    h.seek(a.offset); cpu = hashlib.sha256(h.read(got)).hexdigest()
kvikio.memory_deregister(buf); f.close()
print(json.dumps(dict(bytes=got, register_s=round(reg, 4), read_gib_s=round(got / rd / 2**30, 3),
                      match=gpu == cpu, sha256=gpu[:16])))
