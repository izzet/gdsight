#!/usr/bin/env python3
"""first_touch.py — are the first reads into a freshly registered large buffer slower than later ones?

Registers one --gib GiB device buffer (KvikIO memory_register, or none with --no-register), then fills
it from FILE twice, region by region (--call MiB per pread, KvikIO threads from KVIKIO_NTHREADS), cold
page cache before each pass. Prints each pass's GiB/s; pass 1 touches every region for the first time.
"""
import argparse, json, os, subprocess, time

ap = argparse.ArgumentParser()
ap.add_argument("--file", default="/mnt/nvme1/gdsight-survey/ckpt7b/model-00001-of-00004.safetensors")
ap.add_argument("--gib", type=float, default=3.5)
ap.add_argument("--call", type=int, default=16, help="MiB per pread")
ap.add_argument("--no-register", action="store_true")
a = ap.parse_args()
import cupy  # noqa: E402
import kvikio  # noqa: E402

n = int(a.gib * 2**30) // (a.call << 20) * (a.call << 20)
buf = cupy.empty(n, dtype=cupy.uint8)
cupy.cuda.runtime.deviceSynchronize()
f = kvikio.CuFile(a.file, "r")
t = time.perf_counter()
if not a.no_register:
    kvikio.memory_register(buf)
reg_s = time.perf_counter() - t
res = []
for p in (1, 2):
    subprocess.run("sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null", shell=True)
    t = time.perf_counter()
    futs = [f.pread(buf[o:o + (a.call << 20)], a.call << 20, o) for o in range(0, n, a.call << 20)]
    got = sum(x.get() for x in futs)
    cupy.cuda.runtime.deviceSynchronize()
    res.append(round(got / (time.perf_counter() - t) / 2**30, 3))
f.close()
print(json.dumps(dict(bytes=n, call_MiB=a.call, register=not a.no_register, register_s=round(reg_s, 3),
                      pass1_gib_s=res[0], pass2_gib_s=res[1], threads=os.environ.get("KVIKIO_NTHREADS"))))
