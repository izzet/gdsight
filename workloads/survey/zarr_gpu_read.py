#!/usr/bin/env python3
"""zarr_gpu_read.py — Zarr v3 arrays read whole into GPU memory, the three ways the Zarr/RAPIDS docs offer, against
the same read into host memory. Companion to F5 (HDF5): same 2-D float32 data, value = (row * cols + col) mod 2^24.

  make DIR [--n 32768] [--chunk 256] [--shard 0] [--codec none|zstd]   write DIR/<name>.zarr on the CPU
  read PATH --mode host|zarrgpu|gdsstore|zk [--check]                    one full read, one JSON line

Modes: host = zarr default (numpy result); zarrgpu = zarr.config.enable_gpu() with a LocalStore (zarr reads into
host and copies each chunk to the GPU); gdsstore = enable_gpu() with kvikio.zarr.GDSStore (KvikIO reads each
chunk into device memory); zk = zarr_kvikio.enable() (scverse zarr-kvikio codec pipeline: contiguous reads into
device memory, nvCOMP decode).
"""
import argparse, json, os, subprocess, sys, time
import numpy as np


def make(a):
    import zarr
    from zarr.codecs import ZstdCodec, BytesCodec
    n, c = a.n, a.chunk
    name = f"z{n}_c{c}" + (f"_s{a.shard}" if a.shard else "") + f"_{a.codec}"
    path = os.path.join(a.dir, name + ".zarr")
    kw = dict(shape=(n, n), chunks=(c, c), dtype="float32", overwrite=True)
    if a.shard:
        kw["shards"] = (a.shard, a.shard)
    kw["compressors"] = [ZstdCodec(level=1)] if a.codec == "zstd" else None
    z = zarr.create_array(store=path, **kw)
    rows = max(c, (a.shard or c))
    for r0 in range(0, n, rows):
        r1 = min(n, r0 + rows)
        idx = np.arange(r0 * n, r1 * n, dtype=np.int64).reshape(r1 - r0, n)
        z[r0:r1, :] = (idx % (1 << 24)).astype(np.float32)
    print(json.dumps(dict(made=path, n=n, chunk=c, shard=a.shard, codec=a.codec)))


def check_values(arr, n):
    # every element, on the device for GPU results
    try:
        import cupy as cp
        xp = cp.get_array_module(arr)
    except ImportError:
        xp = np
    idx = xp.arange(n * n, dtype=xp.int64).reshape(n, n)
    want = (idx % (1 << 24)).astype(xp.float32)
    return int((arr != want).sum())


def read(a):
    import zarr
    t_import = time.perf_counter()
    if a.mode == "zk":
        import zarr_kvikio
        cfg = zarr_kvikio.enable()
    elif a.mode in ("zarrgpu", "gdsstore"):
        cfg = zarr.config.enable_gpu()
    else:
        cfg = None
    if a.mode != "host":
        import cupy as cp
        cp.cuda.runtime.free(cp.cuda.runtime.malloc(1))  # init the context outside the timed region
    store = a.path
    if a.mode == "gdsstore":
        from kvikio.zarr import GDSStore
        store = GDSStore(root=a.path)
    z = zarr.open_array(store=store, mode="r")
    t_warm = None
    if a.warmup:  # read one chunk first so one-time setup (cuFile driver open, KvikIO handles) is not timed
        tw = time.perf_counter(); w = min(z.shape[0], 4096); _ = z[:w, :w]  # above zarr-kvikio min_bytes
        if a.mode != "host":
            cp.cuda.runtime.deviceSynchronize()
        t_warm = round(time.perf_counter() - tw, 3)
        subprocess.run(["sudo", "tee", "/proc/sys/vm/drop_caches"], input=b"3", stdout=subprocess.DEVNULL, check=True)
    t0 = time.perf_counter()
    out = z[:]
    if a.mode != "host":
        cp.cuda.runtime.deviceSynchronize()
    dt = time.perf_counter() - t0
    kind = type(out).__module__.split(".")[0]
    bad = check_values(out, z.shape[0]) if a.check else None
    print(json.dumps(dict(workload="zarr_gpu_read", path=os.path.basename(a.path), mode=a.mode, result=kind,
                          shape=list(z.shape), chunks=list(z.chunks), shards=list(z.shards) if z.shards else None,
                          nbytes=int(out.nbytes), warmup_s=t_warm, read_s=round(dt, 3), GB_s=round(out.nbytes / dt / 1e9, 3),
                          bad=bad)), flush=True)


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    m = sp.add_parser("make"); m.add_argument("dir"); m.add_argument("--n", type=int, default=32768)
    m.add_argument("--chunk", type=int, default=256); m.add_argument("--shard", type=int, default=0)
    m.add_argument("--codec", default="none", choices=["none", "zstd"])
    r = sp.add_parser("read"); r.add_argument("path")
    r.add_argument("--mode", default="host", choices=["host", "zarrgpu", "gdsstore", "zk"])
    r.add_argument("--check", action="store_true")
    r.add_argument("--warmup", action="store_true")
    a = ap.parse_args()
    make(a) if a.cmd == "make" else read(a)


if __name__ == "__main__":
    main()
