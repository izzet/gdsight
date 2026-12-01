#!/usr/bin/env python3
"""vllm_kv.py — vLLM with LMCache KV offload: send the same long prompts twice and time each round.

Round 1 computes the KV cache (and, with LMCache, stores it); round 2 sends the same prompts again, so
with LMCache the prefix KV is loaded back instead of recomputed. vLLM's own prefix cache is disabled so
reuse can only come from LMCache. One output token per prompt, so a round is mostly prefill.
--connector lmcache connects to an LMCache MP server (lmcache server --port PORT); kvbm uses Dynamo's KV Block
Manager connector (tiers from DYN_KVBM_CPU_CACHE_GB, DYN_KVBM_DISK_CACHE_GB, DYN_KVBM_DISK_CACHE_DIR); native uses
vLLM's own OffloadingConnector with TieringOffloadingSpec: a CPU tier of --cpu-gb and, with --fs-dir, a filesystem
tier (POSIX O_DIRECT through the CPU tier); none runs vLLM alone.
Prints one JSON line with both round times.
"""
import argparse, json, random, time

ap = argparse.ArgumentParser()
ap.add_argument("ckpt")
ap.add_argument("--connector", choices=["lmcache", "kvbm", "native", "none"], default="lmcache")
ap.add_argument("--cpu-gb", type=float, default=4)
ap.add_argument("--fs-dir")
ap.add_argument("--fs-threads", type=int, default=16)
ap.add_argument("--port", type=int, default=5555)
ap.add_argument("--prompts", type=int, default=16)
ap.add_argument("--tokens", type=int, default=8000)
ap.add_argument("--gpu-mem", type=float, default=0.70)
a = ap.parse_args()

from vllm import LLM, SamplingParams  # noqa: E402
from vllm.config import KVTransferConfig  # noqa: E402

kw = {}
if a.connector == "lmcache":
    kw["kv_transfer_config"] = KVTransferConfig(
        kv_connector="LMCacheMPConnector", kv_role="kv_both",
        kv_connector_extra_config={"lmcache.mp.host": "127.0.0.1", "lmcache.mp.port": a.port})
elif a.connector == "kvbm":
    kw["kv_transfer_config"] = KVTransferConfig(
        kv_connector="DynamoConnector", kv_role="kv_both",
        kv_connector_module_path="kvbm.vllm_integration.connector")
elif a.connector == "native":
    extra = {"spec_name": "TieringOffloadingSpec", "cpu_bytes_to_use": int(a.cpu_gb * 2**30)}
    if a.fs_dir:
        extra["secondary_tiers"] = [{"type": "fs", "root_dir": a.fs_dir, "n_read_threads": a.fs_threads,
                                     "n_write_threads": a.fs_threads}]
    kw["kv_transfer_config"] = KVTransferConfig(kv_connector="OffloadingConnector", kv_role="kv_both",
                                                kv_connector_extra_config=extra)
t0 = time.perf_counter()
llm = LLM(model=a.ckpt, load_format="safetensors", enforce_eager=True, max_model_len=a.tokens + 64,
          gpu_memory_utilization=a.gpu_mem, enable_prefix_caching=False, **kw)
ready = time.perf_counter() - t0
rng = random.Random(0)
prompts = [{"prompt_token_ids": [rng.randrange(1000, 150000) for _ in range(a.tokens)]} for _ in range(a.prompts)]
sp = SamplingParams(max_tokens=1, temperature=0.0)
rounds = []
for r in range(2):
    t = time.perf_counter()
    llm.generate(prompts, sp, use_tqdm=False)
    rounds.append(round(time.perf_counter() - t, 3))
print(json.dumps(dict(workload="vllm_kv", connector=a.connector, prompts=a.prompts, tokens=a.tokens,
                      engine_ready_s=round(ready, 2), round1_s=rounds[0], round2_s=rounds[1])), flush=True)
if a.connector == "kvbm":
    # KVBM 1.6.1 segfaults in its shutdown on vLLM 0.32; skip teardown so the exit status is clean (the
    # tracer only writes a trace when the traced command succeeds).
    import os, sys
    sys.stderr.flush(); os._exit(0)
