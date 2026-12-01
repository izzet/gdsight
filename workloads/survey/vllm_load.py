#!/usr/bin/env python3
"""vllm_load.py — start a vLLM engine on a local checkpoint and report how long weight loading took.

LLM(model=CKPT, load_format=..., enforce_eager=True, max_model_len=2048), single GPU. vLLM's own log lines
"Loading weights took X seconds" and "Model loading took ... and Y seconds" are captured from stderr and
printed with the wall time to engine ready. Run with PYTHONPATH=workloads/survey/no_register to load
fastsafetensors without buffer registration.
"""
import argparse, json, os, re, subprocess, sys, time

ap = argparse.ArgumentParser()
ap.add_argument("ckpt")
ap.add_argument("--load-format", default="fastsafetensors")
a = ap.parse_args()

code = f"""
import time; t=time.perf_counter()
from vllm import LLM
llm = LLM(model={a.ckpt!r}, load_format={a.load_format!r}, enforce_eager=True, max_model_len=2048,
          gpu_memory_utilization=0.85, tensor_parallel_size=1)
print("ENGINE_READY_S", round(time.perf_counter()-t, 3), flush=True)
"""
t0 = time.perf_counter()
p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
log = p.stdout + p.stderr
w = re.findall(r"Loading weights took ([0-9.]+) seconds", log)
m = re.findall(r"Model loading took ([0-9.]+) GiB(?: memory)? and ([0-9.]+) seconds", log)
r = re.findall(r"ENGINE_READY_S ([0-9.]+)", log)
print(json.dumps(dict(workload="vllm_load", load_format=a.load_format, rc=p.returncode,
                      loading_weights_s=float(w[-1]) if w else None,
                      model_loading_s=float(m[-1][1]) if m else None,
                      engine_ready_s=float(r[-1]) if r else None,
                      no_register_patch="no_register" in os.environ.get("PYTHONPATH", ""))))
if p.returncode or not w:
    sys.stderr.write(log[-3000:])
