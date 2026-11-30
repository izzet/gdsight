#!/usr/bin/env python3
import argparse, json, os, sys, time

ap = argparse.ArgumentParser()
ap.add_argument("--file", required=True)
ap.add_argument("--bytes", type=int, default=0, help="bytes to read (default: whole file)")
ap.add_argument("--call-size", type=int, default=0)
ap.add_argument("--shift", type=int, default=0)
ap.add_argument("--host", action="store_true")
ap.add_argument("--threads", type=int)
ap.add_argument("--task-size", type=int)
ap.add_argument("--register", action="store_true")
a = ap.parse_args()
if a.threads:
    os.environ["KVIKIO_NTHREADS"] = str(a.threads)
if a.task_size:
    os.environ["KVIKIO_TASK_SIZE"] = str(a.task_size)

import kvikio, kvikio.defaults
import numpy as np

total = a.bytes or os.path.getsize(a.file) - a.shift
call = a.call_size or total
if a.host:
    buf = np.empty(call, dtype=np.uint8)
else:
    import cupy
    buf = cupy.empty(call, dtype=cupy.uint8)
    cupy.cuda.runtime.deviceSynchronize()

f = kvikio.CuFile(a.file, "r")
reg_s = 0.0
if a.register and not a.host:
    t = time.perf_counter()
    kvikio.memory_register(buf)
    reg_s = time.perf_counter() - t

t0 = time.perf_counter()
done = 0
while done < total:
    n = min(call, total - done)
    got = f.pread(buf[:n], n, a.shift + done).get()
    done += got
    if got == 0:
        break
if not a.host:
    cupy.cuda.runtime.deviceSynchronize()
dt = time.perf_counter() - t0
f.close()

def get(name):
    try:
        return str(kvikio.defaults.get(name))
    except Exception as e:
        return f"n/a ({e.__class__.__name__})"
print(json.dumps(dict(workload="kvikio_read", file=a.file, bytes=done, seconds=round(dt, 4),
                      gib_s=round(done / dt / 2**30, 3), register_s=round(reg_s, 4),
                      gib_s_incl_register=round(done / (dt + reg_s) / 2**30, 3), call_size=call, shift=a.shift, host=a.host, register=a.register,
                      kvikio=kvikio.__version__, compat_mode=get("compat_mode"),
                      task_size=get("task_size"), num_threads=get("num_threads"),
                      gds_threshold=get("gds_threshold"), bounce_buffer_size=get("bounce_buffer_size"))))
