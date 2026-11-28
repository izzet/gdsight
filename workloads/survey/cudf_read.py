#!/usr/bin/env python3
"""cudf_read.py — read a Parquet file to GPU with cuDF (libcudf reads through KvikIO).

Defaults are cuDF's own. A small separate Parquet file is read first so cuFile's driver start-up is not
timed. Variants: --columns a,b,c (projection, which reads only those column chunks).
Prints one JSON line: file bytes, rows, seconds, GiB/s of the file, and the libcudf/KvikIO settings in
the environment.
"""
import argparse, json, os, time

ap = argparse.ArgumentParser()
ap.add_argument("file")
ap.add_argument("--columns", default="")
ap.add_argument("--warm", default="", help="small Parquet file read first (default: FILE.warm.parquet)")
a = ap.parse_args()

import cudf  # noqa: E402
import kvikio.defaults  # noqa: E402

warm = a.warm or a.file + ".warm.parquet"
if not os.path.exists(warm):
    cudf.DataFrame({"x": [1, 2, 3]}).to_parquet(warm)
cudf.read_parquet(warm)

cols = [c for c in a.columns.split(",") if c] or None
t0 = time.perf_counter()
df = cudf.read_parquet(a.file, columns=cols)
n = len(df)
import cupy  # noqa: E402
cupy.cuda.runtime.deviceSynchronize()
dt = time.perf_counter() - t0
size = os.path.getsize(a.file)
env = {k: v for k, v in os.environ.items() if k.startswith(("LIBCUDF_", "KVIKIO_"))}
print(json.dumps(dict(workload="cudf_read", file=a.file, bytes=size, rows=n, columns=a.columns or "all",
                      seconds=round(dt, 4), gib_s=round(size / dt / 2**30, 3), cudf=cudf.__version__,
                      kvikio_compat=str(kvikio.defaults.get("compat_mode")),
                      kvikio_threads=str(kvikio.defaults.get("num_threads")), env=env)))
