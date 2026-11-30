#!/usr/bin/env python3
import argparse, glob, json, os, time

ap = argparse.ArgumentParser()
ap.add_argument("ckpt", help="directory with *.safetensors")
ap.add_argument("--nogds", action="store_true")
ap.add_argument("--no-register", action="store_true")
ap.add_argument("--threads", type=int, default=16)
a = ap.parse_args()

import torch
from fastsafetensors import SafeTensorsFileLoader, SingleGroup
import fastsafetensors

files = sorted(glob.glob(os.path.join(a.ckpt, "*.safetensors")))
total = sum(os.path.getsize(f) for f in files)
torch.cuda.init(); torch.empty(1, device="cuda:0"); torch.cuda.synchronize()

t0 = time.perf_counter()
loader = SafeTensorsFileLoader(SingleGroup(), "cuda:0", nogds=a.nogds, max_threads=a.threads)
loader.add_filenames({0: files})
t1 = time.perf_counter()
fb = loader.copy_files_to_device(use_buf_register=not a.no_register)
n = 0
for k in fb.key_to_rank_lidx.keys() if hasattr(fb, "key_to_rank_lidx") else []:
    n += 1
torch.cuda.synchronize()
t2 = time.perf_counter()
fb.close(); loader.close()
print(json.dumps(dict(workload="fst_load", files=len(files), bytes=total, setup_s=round(t1 - t0, 4),
                      copy_s=round(t2 - t1, 4), gib_s=round(total / (t2 - t1) / 2**30, 3),
                      gib_s_total=round(total / (t2 - t0) / 2**30, 3), nogds=a.nogds,
                      register=not a.no_register, threads=a.threads,
                      fastsafetensors=getattr(fastsafetensors, "__version__", "?"))))
