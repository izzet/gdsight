#!/usr/bin/env python3
"""reg_stall.py — does registering a GPU buffer stall reads, in the same process or in another one?

Mode "reader": read FILE repeatedly with KvikIO (4 threads, 64 MiB calls into a registered buffer) for
--secs seconds and print per-100 ms throughput samples. Mode "register": after --delay seconds, register
(cuFileBufRegister through KvikIO) a fresh --gib GiB buffer --times times, printing when each starts and
ends. Mode "both": run the two in one process (register on the main thread while reader threads read).
All timestamps are CLOCK_MONOTONIC seconds, so separate processes can be lined up.
"""
import argparse, json, os, threading, time

ap = argparse.ArgumentParser()
ap.add_argument("mode", choices=["reader", "register", "both"])
ap.add_argument("--file", default="/mnt/nvme1/gdstrace-smoke/ovh.dat")
ap.add_argument("--secs", type=float, default=8.0)
ap.add_argument("--delay", type=float, default=2.0)
ap.add_argument("--gib", type=float, default=4.0)
ap.add_argument("--times", type=int, default=2)
a = ap.parse_args()
os.environ.setdefault("KVIKIO_NTHREADS", "4")

import cupy  # noqa: E402
import kvikio  # noqa: E402

now = time.monotonic


def reader(stop, samples):
    call = 64 << 20
    buf = cupy.empty(call, dtype=cupy.uint8)
    kvikio.memory_register(buf)
    size = os.path.getsize(a.file) // call * call
    off, t_last, got = 0, now(), 0
    with kvikio.CuFile(a.file, "r") as f:
        while not stop.is_set():
            got += f.pread(buf, call, off).get()
            off = (off + call) % size
            t = now()
            if t - t_last >= 0.1:
                samples.append((round(t, 3), round(got / (t - t_last) / 2**30, 3)))
                t_last, got = t, 0


def register(events):
    time.sleep(a.delay)
    for _ in range(a.times):
        b = cupy.empty(int(a.gib * 2**30), dtype=cupy.uint8)
        cupy.cuda.runtime.deviceSynchronize()
        t0 = now()
        kvikio.memory_register(b)
        t1 = now()
        events.append((round(t0, 3), round(t1, 3)))
        kvikio.memory_deregister(b)
        del b
        time.sleep(0.5)


samples, events, stop = [], [], threading.Event()
if a.mode in ("reader", "both"):
    th = threading.Thread(target=reader, args=(stop, samples))
    th.start()
if a.mode in ("register", "both"):
    register(events)
if a.mode in ("reader", "both"):
    end = now() + (a.secs if a.mode == "reader" else 1.0)
    while now() < end:
        time.sleep(0.05)
    stop.set(); th.join()
print(json.dumps(dict(mode=a.mode, samples=samples, registrations=events)))
