#!/usr/bin/env python3
"""nvtx_pipeline.py — E37: a training-like loop annotated with NVTX regions, for nanalyzer's region handling and its
unoverlapped-stall measurement (the author's work in submission) on GPU I/O.

Each step fetches one batch from a file into GPU memory with KvikIO and then runs GPU compute (matrix multiplies)
on it. Regions, in NVTX domain "pipeline": epoch > step > {fetch | wait_batch, compute}; fetch runs on the main
thread (--mode serial) or on a prefetch thread that stays one batch ahead (--mode prefetch). --read-size splits a
batch into reads of that size: below KvikIO's 16 KiB GDS threshold they go through POSIX and a host bounce buffer.
Prints one JSON line with the wall time and the time spent in each region kind."""
import argparse, json, queue, threading, time

import cupy as cp
import kvikio
import nvtx

ap = argparse.ArgumentParser()
ap.add_argument("--file", default="/mnt/nvme1/gdsight-survey/gdsio_write.dat")
ap.add_argument("--mode", choices=["serial", "prefetch"], default="serial")
ap.add_argument("--epochs", type=int, default=2)
ap.add_argument("--steps", type=int, default=20)
ap.add_argument("--batch-mib", type=int, default=64)
ap.add_argument("--read-size", type=int, default=0, help="bytes per read call (0: one call per batch)")
ap.add_argument("--compute-ms", type=float, default=30.0, help="GPU compute per step")
a = ap.parse_args()

D = "pipeline"
nbytes = a.batch_mib << 20
f = kvikio.CuFile(a.file, "r")
fsize = f.nbytes() if hasattr(f, "nbytes") else 4 << 30
offset = [0]
spent = {"fetch": 0.0, "wait_batch": 0.0, "compute": 0.0}


def fetch(buf):
    off = offset[0]
    offset[0] = (off + nbytes) % (fsize - nbytes)
    t = time.perf_counter()
    with nvtx.annotate("fetch", domain=D, payload=nbytes):
        if a.read_size <= 0:
            f.read(buf, nbytes, off)
        else:
            futs = [f.pread(buf[o:o + a.read_size], a.read_size, off + o) for o in range(0, nbytes, a.read_size)]
            for fu in futs:
                fu.get()
    return time.perf_counter() - t


x = cp.random.rand(4096, 4096, dtype=cp.float32)
with nvtx.annotate("calibrate", domain=D):
    for _ in range(3):
        y = x @ x
    cp.cuda.Device().synchronize()
    t = time.perf_counter()
    for _ in range(10):
        y = x @ x
    cp.cuda.Device().synchronize()
    per_mm = (time.perf_counter() - t) / 10
reps = max(1, round(a.compute_ms / 1e3 / per_mm))


def compute(buf):
    with nvtx.annotate("compute", domain=D):
        s = buf[:1 << 20].view(cp.float32).sum()   # touch the batch
        z = x
        for _ in range(reps):
            z = z @ x
            z /= 4096.0
        cp.cuda.Device().synchronize()
        return float(s)


bufs = [cp.empty(nbytes, dtype=cp.uint8) for _ in range(2)]
t0 = time.perf_counter()
if a.mode == "serial":
    for e in range(a.epochs):
        with nvtx.annotate(f"epoch", domain=D, payload=e):
            for s in range(a.steps):
                with nvtx.annotate("step", domain=D, payload=s):
                    spent["fetch"] += fetch(bufs[0])
                    t = time.perf_counter(); compute(bufs[0]); spent["compute"] += time.perf_counter() - t
else:
    total = a.epochs * a.steps
    ready, free = queue.Queue(), queue.Queue()
    for b in bufs:
        free.put(b)

    def producer():
        for _ in range(total):
            b = free.get()
            spent["fetch"] += fetch(b)
            ready.put(b)

    th = threading.Thread(target=producer, name="prefetch", daemon=True)
    th.start()
    for e in range(a.epochs):
        with nvtx.annotate("epoch", domain=D, payload=e):
            for s in range(a.steps):
                with nvtx.annotate("step", domain=D, payload=s):
                    t = time.perf_counter()
                    with nvtx.annotate("wait_batch", domain=D):
                        b = ready.get()
                    spent["wait_batch"] += time.perf_counter() - t
                    t = time.perf_counter(); compute(b); spent["compute"] += time.perf_counter() - t
                    free.put(b)
    th.join()
wall = time.perf_counter() - t0
print(json.dumps({"workload": "nvtx_pipeline", "mode": a.mode, "epochs": a.epochs, "steps": a.steps,
                  "batch_mib": a.batch_mib, "read_size": a.read_size, "compute_ms_target": a.compute_ms,
                  "matmuls_per_step": reps, "wall_s": round(wall, 4),
                  **{k + "_s": round(v, 4) for k, v in spent.items()}}))
