#!/usr/bin/env python3
"""torch_gds_load.py — load safetensors shards to GPU with PyTorch's torch.cuda.gds.GdsFile.

One GdsFile per shard and one load_storage per tensor, at the tensor's offset in the file (8-byte header
length + JSON header + the tensor's data_offsets), into a fresh CUDA tensor of the tensor's size. This
is the direct way to use GdsFile on a safetensors checkpoint.
Variants: --register (torch.cuda.gds.gds_register_buffer on each destination before reading).
Prints one JSON line: bytes, seconds, GiB/s, tensors, and how many tensor offsets / sizes are 4 KiB
aligned.
"""
import argparse, glob, json, os, struct, time

ap = argparse.ArgumentParser()
ap.add_argument("ckpt")
ap.add_argument("--register", action="store_true")
ap.add_argument("--files", type=int, default=0, help="only the first N shards")
a = ap.parse_args()

import torch  # noqa: E402

files = sorted(glob.glob(os.path.join(a.ckpt, "*.safetensors")))
if a.files:
    files = files[:a.files]
plan = []
for fn in files:
    with open(fn, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        hdr = json.loads(f.read(n))
    base = 8 + n
    for name, meta in hdr.items():
        if name == "__metadata__":
            continue
        s, e = meta["data_offsets"]
        plan.append((fn, name, base + s, e - s))
torch.cuda.init(); torch.empty(1, device="cuda:0"); torch.cuda.synchronize()
# Start the cuFile driver before timing (first GdsFile open), as an application would have done once.
_warm = torch.cuda.gds.GdsFile(files[0], os.O_RDONLY); del _warm

t0 = time.perf_counter()
out, total = {}, 0
handles = {fn: torch.cuda.gds.GdsFile(fn, os.O_RDONLY) for fn in files}
for fn, name, off, nb in plan:
    t = torch.empty(nb, dtype=torch.uint8, device="cuda:0")
    st = t.untyped_storage()
    if a.register:
        torch.cuda.gds.gds_register_buffer(st)
    handles[fn].load_storage(st, off)
    out[name] = t
    total += nb
torch.cuda.synchronize()
dt = time.perf_counter() - t0
print(json.dumps(dict(workload="torch_gds_load", files=len(files), tensors=len(plan), bytes=total,
                      seconds=round(dt, 4), gib_s=round(total / dt / 2**30, 3), register=a.register,
                      offset_4k_aligned=sum(1 for p in plan if p[2] % 4096 == 0),
                      size_4k_multiple=sum(1 for p in plan if p[3] % 4096 == 0),
                      torch=torch.__version__)))
