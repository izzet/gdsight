#!/usr/bin/env python3
"""legate_h5.py — Legate's HDF5 reader (legate.io.hdf5.from_file) on one GPU, with and without its GDS VFD.

  make  DIR            write the same float32 array (--rows x --cols, default 32768 x 32768 = 4 GiB) to DIR as
                       contig.h5 (contiguous), chunk256k.h5 (256 x 256 chunks = 256 KiB) and chunk4m.h5
                       (1024 x 1024 chunks = 4 MiB); rowchunk.h5 (full-width chunks of ~2 MiB, made only with ONLY=rowchunk); value = row * cols + col (mod 2^24), so reads can be checked.
  read  FILE           read dataset "data" with from_file onto the GPU, wait for it, time it, and check a sample of
                       rows. Run under Legate with --gpus 1; --io-use-vfd-gds (or LEGATE_CONFIG) turns on GDS.
Prints one JSON line.
"""
import argparse, json, os, sys, time

ap = argparse.ArgumentParser()
ap.add_argument("cmd", choices=["make", "read"])
ap.add_argument("path")
ap.add_argument("--rows", type=int, default=32768)
ap.add_argument("--cols", type=int, default=32768)
a = ap.parse_args()

import numpy as np  # noqa: E402

MOD = 1 << 24


def expected(r0, r1, cols):
    rr = np.arange(r0, r1, dtype=np.int64).reshape(-1, 1)
    return ((rr * cols + np.arange(cols, dtype=np.int64)) % MOD).astype(np.float32)


if a.cmd == "make":
    import h5py
    os.makedirs(a.path, exist_ok=True)
    sets = (("contig", None), ("chunk256k", (256, 256)), ("chunk4m", (1024, 1024)),
            ("rowchunk", (max(1, (2 << 20) // (4 * a.cols)), a.cols)))   # full-width chunks of ~2 MiB
    if os.environ.get("ONLY"):
        sets = [x for x in sets if x[0] == os.environ["ONLY"]]
    for name, chunks in sets:
        fn = os.path.join(a.path, f"{name}.h5")
        with h5py.File(fn, "w") as f:
            d = f.create_dataset("data", (a.rows, a.cols), dtype=np.float32, chunks=chunks)
            step = 1024
            for r in range(0, a.rows, step):
                d[r:r + step] = expected(r, min(r + step, a.rows), a.cols)
        print(json.dumps(dict(made=fn, chunks=chunks, bytes=os.path.getsize(fn))), flush=True)
    sys.exit(0)

if os.environ.get("LEGATE_H5_STUB_H5PY") == "1":
    # legate.io.hdf5 imports h5py (for from_file_batched only); a stub keeps h5py's own HDF5 out of the process,
    # so an LD_PRELOAD shim on HDF5 symbols binds to Legate's bundled HDF5 alone.
    import types
    sys.modules["h5py"] = types.ModuleType("h5py")
from legate.core import get_legate_runtime  # noqa: E402
from legate.io.hdf5 import from_file  # noqa: E402

rt = get_legate_runtime()
cfg = os.environ.get("LEGATE_CONFIG", "")
t0 = time.perf_counter()
arr = from_file(a.path, dataset_name="data")
rt.issue_execution_fence(block=True)
dt = time.perf_counter() - t0
shape = tuple(arr.shape)
nbytes = int(np.prod(shape)) * 4
ok = None
try:
    host = np.asarray(arr.get_physical_array())   # pulls to host for the check (not timed)
    rows = sorted({0, shape[0] // 3, shape[0] // 2, shape[0] - 1})
    ok = all(np.array_equal(host[r], expected(r, r + 1, shape[1])[0]) for r in rows)
except Exception as e:   # the check is best effort: the timed read already happened
    ok = f"check skipped: {type(e).__name__}: {e}"[:120]
print(json.dumps(dict(workload="legate_h5", file=os.path.basename(a.path), gds="--io-use-vfd-gds" in cfg + " ".join(sys.argv),
                      legate_config=cfg, shape=list(shape), read_s=round(dt, 3), GB_s=round(nbytes / dt / 1e9, 3),
                      check=ok)), flush=True)
