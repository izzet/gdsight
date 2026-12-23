#!/usr/bin/env python3
"""sgl_kv.py — SGLang with HiCache: send the same long prompts twice and time each round.

The SGLang counterpart of vllm_kv.py: same random prompts (16 x 8,000 tokens, seed 0), one output token, so a
round is mostly prefill. --storage none runs HiCache with GPU (L1) and host (L2) tiers only; --storage nixl adds
the NIXL L3 storage tier, whose plugin comes from SGLANG_HICACHE_NIXL_BACKEND_PLUGIN (POSIX, GDS_MT, GDS) and
directory from SGLANG_HICACHE_NIXL_BACKEND_STORAGE_DIR. --no-hicache runs plain SGLang (radix cache in GPU only).
GPU and host pools are sized (--mem-fraction, --host-gb) so that L1 + L2 cannot hold all the KV; round 2 then
has to come from L3 or be recomputed. Prints one JSON line.
"""
import argparse, json, os, random, time


def main():

    ap = argparse.ArgumentParser()
    ap.add_argument("ckpt")
    ap.add_argument("--storage", choices=["none", "nixl"], default="nixl")
    ap.add_argument("--no-hicache", action="store_true")
    ap.add_argument("--prompts", type=int, default=16)
    ap.add_argument("--tokens", type=int, default=8000)
    ap.add_argument("--mem-fraction", type=float, default=0.45)
    ap.add_argument("--host-gb", type=int, default=4)
    ap.add_argument("--layout", default="page_first")
    ap.add_argument("--prefetch", default="wait_complete")
    ap.add_argument("--seq2", action="store_true", help="send round 2 one prompt at a time")
    a = ap.parse_args()

    import sglang as sgl  # noqa: E402

    kw = dict(model_path=a.ckpt, page_size=64, mem_fraction_static=a.mem_fraction, disable_cuda_graph=True,
              context_length=a.tokens + 64, log_level=os.environ.get("SGL_LOG", "warning"))
    if not a.no_hicache:
        kw.update(enable_hierarchical_cache=True, hicache_size=a.host_gb, hicache_write_policy="write_through",
                  hicache_mem_layout=a.layout)
        if a.storage == "nixl":
            kw.update(hicache_storage_backend="nixl", hicache_storage_prefetch_policy=a.prefetch)
    t0 = time.perf_counter()
    llm = sgl.Engine(**kw)
    ready = time.perf_counter() - t0
    rng = random.Random(0)
    prompts = [[rng.randrange(1000, 150000) for _ in range(a.tokens)] for _ in range(a.prompts)]
    sp = {"max_new_tokens": 1, "temperature": 0.0}
    rounds = []
    for r in range(2):
        t = time.perf_counter()
        if r == 1 and a.seq2:
            for p in prompts:
                llm.generate(input_ids=[p], sampling_params=sp)
        else:
            llm.generate(input_ids=prompts, sampling_params=sp)
        rounds.append(round(time.perf_counter() - t, 3))
        if r == 0:
            time.sleep(float(os.environ.get("SGL_KV_PAUSE", "0")))   # optional: let write-through finish
            if os.environ.get("SGL_KV_DROP") == "1":   # optional: evict the page cache so round 2 reads the drive
                os.system("sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null")
    print(json.dumps(dict(workload="sgl_kv", hicache=not a.no_hicache, storage=a.storage,
                          plugin=os.environ.get("SGLANG_HICACHE_NIXL_BACKEND_PLUGIN", "auto"), layout=a.layout, seq2=a.seq2, drop_between=os.environ.get("SGL_KV_DROP") == "1",
                              pause_s=float(os.environ.get("SGL_KV_PAUSE", "0")),
                          prompts=a.prompts, tokens=a.tokens, engine_ready_s=round(ready, 2),
                          round1_s=rounds[0], round2_s=rounds[1])), flush=True)
    llm.shutdown()


if __name__ == "__main__":   # SGLang spawns its scheduler, which re-imports this file
    main()
