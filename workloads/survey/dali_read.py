#!/usr/bin/env python3
"""dali_read.py — one epoch of a .npy dataset through DALI's numpy reader on the GPU (GDS path).

fn.readers.numpy(device="gpu") reads with cuFile; defaults otherwise. --make N:SIZE first writes N
float32 .npy files of SIZE bytes each into DIR (np.save, so each file carries the usual 128-byte .npy
header and its data starts at offset 128). Variants: --batch, --threads, --prefetch (pipeline), --reader-prefetch (reader).
Prints one JSON line: files, bytes, seconds, GiB/s.
"""
import argparse, glob, json, os, time

ap = argparse.ArgumentParser()
ap.add_argument("dir")
ap.add_argument("--make", default="", help="N:SIZE, write N files of SIZE bytes first")
ap.add_argument("--batch", type=int, default=16)
ap.add_argument("--threads", type=int, default=4)
ap.add_argument("--prefetch", type=int, default=2, help="pipeline prefetch_queue_depth (DALI default 2)")
ap.add_argument("--reader-prefetch", type=int, default=1, help="reader prefetch_queue_depth (DALI default 1)")
a = ap.parse_args()

import numpy as np  # noqa: E402

if a.make:
    n, size = (int(x) for x in a.make.split(":"))
    os.makedirs(a.dir, exist_ok=True)
    rng = np.random.default_rng(0)
    for i in range(n):
        np.save(os.path.join(a.dir, f"s{i:06d}.npy"), rng.random(size // 4, dtype=np.float32))
    print(json.dumps(dict(made=n, size=size)))
    raise SystemExit

from nvidia.dali import fn, pipeline_def  # noqa: E402
import nvidia.dali as dali  # noqa: E402

files = sorted(glob.glob(os.path.join(a.dir, "*.npy")))
total = sum(os.path.getsize(f) for f in files)


@pipeline_def(batch_size=a.batch, num_threads=a.threads, device_id=0, prefetch_queue_depth=a.prefetch)
def pipe():
    return fn.readers.numpy(device="gpu", file_root=a.dir, file_filter="*.npy", name="r",
                            prefetch_queue_depth=a.reader_prefetch)


p = pipe()
p.build()
steps = (len(files) + a.batch - 1) // a.batch
t0 = time.perf_counter()
for _ in range(steps):
    out, = p.run()
    out.as_tensor() if hasattr(out, "as_tensor") else None
dt = time.perf_counter() - t0
print(json.dumps(dict(workload="dali_read", files=len(files), bytes=total, batch=a.batch, threads=a.threads, prefetch=a.prefetch, reader_prefetch=a.reader_prefetch,
                      seconds=round(dt, 4), gib_s=round(total / dt / 2**30, 3), dali=dali.__version__)))
