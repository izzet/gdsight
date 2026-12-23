#!/usr/bin/env python3
"""fst_parallel.py — load a checkpoint the way vLLM's --load-format fastsafetensors does (TP=1).

Mirrors vllm/model_executor/model_loader/weight_utils.py:fastsafetensors_weights_iterator:
ParallelLoader(pg=SingleGroup(), hf_weights_files=sorted shards, queue_size=0, device="cuda:0",
nogds=False) and iterate_weights(). vLLM exposes no buffer-registration setting, so ParallelLoader calls
copy_files_to_device with fastsafetensors' default (use_buf_register=True). --no-register patches only
that argument, to measure what the default costs.
Prints one JSON line: bytes, seconds, GiB/s, tensors.
"""
import argparse, functools, glob, json, os, time

ap = argparse.ArgumentParser()
ap.add_argument("ckpt")
ap.add_argument("--no-register", action="store_true")
a = ap.parse_args()

import torch  # noqa: E402
from fastsafetensors import SingleGroup  # noqa: E402
from fastsafetensors.parallel_loader import ParallelLoader  # noqa: E402

files = sorted(glob.glob(os.path.join(a.ckpt, "*.safetensors")))
total = sum(os.path.getsize(f) for f in files)
torch.cuda.init(); torch.empty(1, device="cuda:0"); torch.cuda.synchronize()

t0 = time.perf_counter()
pl = ParallelLoader(pg=SingleGroup(), hf_weights_files=files, queue_size=0, use_tqdm_on_load=False,
                    device="cuda:0", nogds=False)
if a.no_register:
    pl.loader.copy_files_to_device = functools.partial(pl.loader.copy_files_to_device, use_buf_register=False)
n = 0
for name, tensor in pl.iterate_weights():
    n += 1
torch.cuda.synchronize()
dt = time.perf_counter() - t0
pl.close()
print(json.dumps(dict(workload="fst_parallel", files=len(files), bytes=total, tensors=n, seconds=round(dt, 4),
                      gib_s=round(total / dt / 2**30, 3), register=not a.no_register)))
