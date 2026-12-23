#!/usr/bin/env python3
"""ds_zero_offload.py — DeepSpeed ZeRO-3 training with parameters offloaded to NVMe (ZeRO-Infinity), the path where
DeepSpeed uses its GDS handle (aio.use_gds: partitioned_param_swapper pins one GPU swap buffer and reads/writes
parameter partitions with cuFile). The optimizer is offloaded to CPU (DeepSpeed's optimizer swapper has no GDS
path). Model: a stack of bf16 Linear layers (no HF dependency). Single GPU, single process.

Prints one JSON line: config, model size, time to deepspeed.initialize, per-step times, peak GPU memory, the
CUFILE_ENV_PATH_JSON the process ended up with, and nvidia-fs counter deltas over the steps.

Usage: ds_zero_offload.py NVME_DIR [--gds] [--layers 24] [--hidden 8192] [--steps 6] [--batch 8] [--seq 512]
       [--buffer-count 10] [--buffer-mib 200] [--block-mib 1] [--qd 32] [--threads 8]
"""
import argparse, ctypes, json, os, time
import torch
import torch.nn as nn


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


class Net(nn.Module):
    def __init__(self, layers, hidden):
        super().__init__()
        self.layers = nn.ModuleList(nn.Linear(hidden, hidden, bias=False) for _ in range(layers))

    def forward(self, x):
        for l in self.layers:
            x = torch.nn.functional.gelu(l(x))
        return x.float().pow(2).mean()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("nvme")
    ap.add_argument("--gds", action="store_true")
    ap.add_argument("--layers", type=int, default=24)
    ap.add_argument("--hidden", type=int, default=8192)
    ap.add_argument("--steps", type=int, default=6)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--seq", type=int, default=512)
    ap.add_argument("--buffer-count", type=int, default=10)
    ap.add_argument("--buffer-mib", type=int, default=200)
    ap.add_argument("--block-mib", type=int, default=1)
    ap.add_argument("--qd", type=int, default=32)
    ap.add_argument("--threads", type=int, default=8)
    a = ap.parse_args()
    for k, v in dict(RANK="0", LOCAL_RANK="0", WORLD_SIZE="1", MASTER_ADDR="127.0.0.1", MASTER_PORT="29571").items():
        os.environ.setdefault(k, v)
    import deepspeed
    env0 = os.environ.get("CUFILE_ENV_PATH_JSON")
    cfg = {
        "train_micro_batch_size_per_gpu": a.batch,
        "gradient_accumulation_steps": 1,
        "bf16": {"enabled": True},
        "optimizer": {"type": "AdamW", "params": {"lr": 1e-5}},
        "zero_optimization": {
            "stage": 3,
            "offload_param": {"device": "nvme", "nvme_path": a.nvme, "pin_memory": True,
                              "buffer_count": a.buffer_count, "buffer_size": (a.buffer_mib << 20) // 2,
                              "max_in_cpu": 0},
            "offload_optimizer": {"device": "cpu", "pin_memory": True},
            "stage3_param_persistence_threshold": 0,
        },
        "aio": {"use_gds": a.gds, "block_size": a.block_mib << 20, "queue_depth": a.qd,
                "intra_op_parallelism": a.threads, "single_submit": False, "overlap_events": True},
        "steps_per_print": 1 << 30,
        "wall_clock_breakdown": False,
    }
    t0 = time.perf_counter()
    with deepspeed.zero.Init(config_dict_or_path=cfg):
        model = Net(a.layers, a.hidden)
    nparams = sum(p.ds_numel for p in model.parameters())
    engine, _, _, _ = deepspeed.initialize(model=model, model_parameters=model.parameters(), config=cfg)
    torch.cuda.synchronize()
    t_init = time.perf_counter() - t0
    libc = ctypes.CDLL(None); libc.getenv.restype = ctypes.c_char_p
    env_c = libc.getenv(b"CUFILE_ENV_PATH_JSON"); env_c = env_c.decode() if env_c else None
    x = torch.randn(a.batch, a.seq, a.hidden, device="cuda", dtype=torch.bfloat16)
    steps = []
    s0 = nvfs()
    for i in range(a.steps):
        torch.cuda.synchronize(); t = time.perf_counter()
        loss = engine(x)
        engine.backward(loss)
        engine.step()
        torch.cuda.synchronize(); steps.append(round(time.perf_counter() - t, 3))
    s1 = nvfs()
    print(json.dumps(dict(workload="ds_zero_offload", gds=a.gds, params=nparams, layers=a.layers, hidden=a.hidden,
                          batch=a.batch, seq=a.seq, buffer_count=a.buffer_count, buffer_mib=a.buffer_mib,
                          block_mib=a.block_mib, qd=a.qd, threads=a.threads, init_s=round(t_init, 2),
                          step_s=steps, loss=float(loss), peak_gpu_gib=round(torch.cuda.max_memory_allocated() / 2**30, 2),
                          env_before=env0, env_after_c=env_c,
                          nvfs_reads=(s1.get("Reads", 0) - s0.get("Reads", 0)) if s0 else None,
                          nvfs_writes=(s1.get("Writes", 0) - s0.get("Writes", 0)) if s0 else None)), flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
