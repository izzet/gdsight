#!/usr/bin/env python3
"""ds_fastpersist.py — DeepSpeed FastPersist (deepspeed.io.FastFileWriter) checkpoint writes of a GPU state dict,
the way DeepSpeed's checkpoint writer factory sets it up: aio (pinned CPU I/O buffer) or GDS (pinned GPU I/O
buffer, gds_handle.pin_device_tensor), double-buffered, against plain torch.save + fsync. Every save is verified
by torch.load(map_location="cuda") and an exact comparison.

Usage: ds_fastpersist.py DIR [--mode torch|aio|gds] [--gib 4] [--tensors 64] [--buf-mib 1024] [--reps 3]
       [--block-mib 1] [--qd 32] [--threads 8]
"""
import argparse, json, os, subprocess, time
import torch


def drop():
    subprocess.run(["sudo", "tee", "/proc/sys/vm/drop_caches"], input=b"3", stdout=subprocess.DEVNULL, check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--mode", default="gds", choices=["torch", "aio", "gds"])
    ap.add_argument("--gib", type=float, default=4.0)
    ap.add_argument("--tensors", type=int, default=64)
    ap.add_argument("--buf-mib", type=int, default=1024)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--block-mib", type=int, default=1)
    ap.add_argument("--qd", type=int, default=32)
    ap.add_argument("--threads", type=int, default=8)
    a = ap.parse_args()
    torch.cuda.init()
    per = int(a.gib * (1 << 30)) // a.tensors // 2  # bf16 elements per tensor
    g = torch.Generator(device="cuda").manual_seed(3)
    sd = {f"layer{i}.weight": torch.randn(per, generator=g, device="cuda", dtype=torch.float32).to(torch.bfloat16)
          for i in range(a.tensors)}
    nbytes = sum(t.numel() * t.element_size() for t in sd.values())
    torch.cuda.synchronize()

    handle = None; t_setup = 0.0
    if a.mode != "torch":
        from deepspeed.io import FastFileWriter, FastFileWriterConfig
        from deepspeed.ops.op_builder import AsyncIOBuilder, GDSBuilder
        t0 = time.perf_counter()
        block = a.block_mib << 20
        if a.mode == "gds":
            handle = GDSBuilder().load().gds_handle(block, a.qd, False, True, a.threads)
            io_buf = torch.zeros(a.buf_mib << 20, dtype=torch.uint8, device="cuda")
            handle.pin_device_tensor(io_buf)
        else:
            handle = AsyncIOBuilder().load().aio_handle(block, a.qd, False, True, a.threads)
            io_buf = handle.new_cpu_locked_tensor(a.buf_mib << 20, torch.empty(0, dtype=torch.uint8))
        t_setup = time.perf_counter() - t0

    path = os.path.join(a.dir, f"fp_{a.mode}.pt")
    runs = []
    for r in range(a.reps):
        if os.path.exists(path):
            os.unlink(path)
        drop()
        torch.cuda.synchronize()
        t0 = time.perf_counter()
        stats = None
        if a.mode == "torch":
            with open(path, "wb") as f:
                torch.save(sd, f)
                f.flush(); os.fsync(f.fileno())
        else:
            cfg = FastFileWriterConfig(dnvme_handle=handle, pinned_tensor=io_buf, double_buffer=True)
            w = FastFileWriter(file_path=path, config=cfg)
            torch.save(sd, w)
            w.close()
            stats = {k: (round(v, 3) if isinstance(v, float) else v) for k, v in w._stats.items()}
        dt = time.perf_counter() - t0
        drop()
        back = torch.load(path, map_location="cuda", weights_only=True)
        ok = all(torch.equal(back[k], sd[k]) for k in sd)
        del back
        runs.append(dict(rep=r, save_s=round(dt, 3), GB_s=round(nbytes / dt / 1e9, 3), ok=ok,
                         file_bytes=os.path.getsize(path), stats=stats))
    print(json.dumps(dict(workload="ds_fastpersist", mode=a.mode, bytes=nbytes, tensors=a.tensors,
                          buf_mib=a.buf_mib, setup_s=round(t_setup, 3), runs=runs)), flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
