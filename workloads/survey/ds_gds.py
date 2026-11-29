#!/usr/bin/env python3
"""ds_gds.py — DeepSpeed DeepNVMe (0.20.2) tensor I/O between GPU memory and a local NVMe file, the way the DeepNVMe
tutorial and FastPersist use it: a gds_handle (GPUDirect Storage) or an aio_handle (libaio through a pinned CPU
bounce buffer), one pinned GPU tensor, async_pwrite + wait, then async_pread + wait into a second tensor, verified.

Reports one JSON line: handle kind and settings, time to pin (cuFileBufRegister) the tensors, write and read GB/s,
whether the data matched, the CUFILE_ENV_PATH_JSON the process ended up with, whether that path exists, and the
nvidia-fs read/write counter deltas (nonzero only when nvidia-fs, not P2PDMA or compat mode, moved the data).

Usage: ds_gds.py DIR [--handle gds|aio] [--gib 1] [--block-mib 1] [--qd 32] [--threads 8] [--reps 3]
"""
import argparse, json, os, subprocess, time
import torch
from deepspeed.ops.op_builder import AsyncIOBuilder, GDSBuilder


def nvfs():
    try:
        out = {}
        for line in open("/proc/driver/nvidia-fs/stats"):
            for key in ("Reads", "Writes"):
                if line.startswith(key) and "n=" in line:
                    out[key] = int(line.split("n=")[1].split()[0])
        return out
    except OSError:
        return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--handle", default="gds", choices=["gds", "aio"])
    ap.add_argument("--gib", type=float, default=1.0)
    ap.add_argument("--block-mib", type=int, default=1)
    ap.add_argument("--qd", type=int, default=32)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--reps", type=int, default=3)
    a = ap.parse_args()
    env0 = os.environ.get("CUFILE_ENV_PATH_JSON")
    n = int(a.gib * (1 << 30))
    torch.cuda.init()
    block = a.block_mib << 20
    t0 = time.perf_counter()
    if a.handle == "gds":
        h = GDSBuilder().load().gds_handle(block, a.qd, False, True, a.threads)
    else:
        h = AsyncIOBuilder().load().aio_handle(block, a.qd, False, True, a.threads)
    t_handle = time.perf_counter() - t0
    env1 = os.environ.get("CUFILE_ENV_PATH_JSON")  # putenv in C++ is visible here only via os.getenv refresh
    import ctypes
    libc = ctypes.CDLL(None)
    libc.getenv.restype = ctypes.c_char_p
    env_c = libc.getenv(b"CUFILE_ENV_PATH_JSON")
    env_c = env_c.decode() if env_c else None

    src = torch.empty(n, dtype=torch.uint8, device="cuda")
    dst = torch.empty(n, dtype=torch.uint8, device="cuda")
    g = torch.Generator(device="cuda").manual_seed(1)
    src.random_(0, 256, generator=g)
    torch.cuda.synchronize()
    t_pin = None
    if a.handle == "gds":
        t0 = time.perf_counter(); h.pin_device_tensor(src); h.pin_device_tensor(dst); t_pin = time.perf_counter() - t0

    path = os.path.join(a.dir, f"ds_gds_{a.handle}.bin")
    rows = []
    for r in range(a.reps):
        if os.path.exists(path):
            os.unlink(path)
        s0 = nvfs()
        t0 = time.perf_counter(); h.async_pwrite(src, path); w_ok = h.wait(); tw = time.perf_counter() - t0
        os.sync()
        subprocess.run(["sudo", "tee", "/proc/sys/vm/drop_caches"], input=b"3", stdout=subprocess.DEVNULL, check=True)
        dst.zero_(); torch.cuda.synchronize()
        s1 = nvfs()
        t0 = time.perf_counter(); h.async_pread(dst, path); r_ok = h.wait(); tr = time.perf_counter() - t0
        torch.cuda.synchronize()
        s2 = nvfs()
        ok = bool(torch.equal(src, dst))
        rows.append(dict(rep=r, write_s=round(tw, 3), write_GB_s=round(n / tw / 1e9, 3), read_s=round(tr, 3),
                         read_GB_s=round(n / tr / 1e9, 3), wait_w=w_ok, wait_r=r_ok, data_ok=ok,
                         nvfs_writes=s1.get("Writes", 0) - s0.get("Writes", 0) if s0 else None,
                         nvfs_reads=s2.get("Reads", 0) - s1.get("Reads", 0) if s1 else None))
    if a.handle == "gds":
        h.unpin_device_tensor(src); h.unpin_device_tensor(dst)
    print(json.dumps(dict(workload="ds_gds", handle=a.handle, bytes=n, block=block, qd=a.qd, threads=a.threads,
                          handle_s=round(t_handle, 3), pin2_s=None if t_pin is None else round(t_pin, 3),
                          env_before=env0, env_after_py=env1, env_after_c=env_c,
                          env_after_exists=bool(env_c and os.path.exists(env_c)),
                          local_cufile_json=open("local_cufile.json").read() if os.path.exists("local_cufile.json") else None,
                          runs=rows)))


if __name__ == "__main__":
    main()
