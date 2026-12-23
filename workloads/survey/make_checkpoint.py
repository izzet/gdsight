#!/usr/bin/env python3
"""make_checkpoint.py — write a synthetic safetensors checkpoint with a real 7B model's tensor shapes.

Shapes follow Qwen2.5-7B (hidden 3584, intermediate 18944, 28 layers, 28 query / 4 KV heads of 128,
vocabulary 152064), or Qwen2.5-14B with --shape 14b, bf16, sharded the way Hugging Face shards it (~4 GB per file), with the usual
model.safetensors.index.json. Tensor values are uninitialised memory; only the layout matters for I/O.

Usage: make_checkpoint.py OUTDIR [--layers N] [--shard-gb G]
"""
import argparse, json, os

import torch
from safetensors.torch import save_file

ap = argparse.ArgumentParser()
ap.add_argument("outdir")
ap.add_argument("--layers", type=int, default=28)
ap.add_argument("--shard-gb", type=float, default=4.0)
ap.add_argument("--shape", choices=["7b", "14b"], default="7b", help="Qwen2.5-7B or Qwen2.5-14B tensor shapes")
a = ap.parse_args()

if a.shape == "14b":   # Qwen2.5-14B: hidden 5120, intermediate 13824, 48 layers, 40 query / 8 KV heads
    H, I, V, NQ, NKV, D = 5120, 13824, 152064, 40, 8, 128
    if a.layers == 28:
        a.layers = 48
else:
    H, I, V, NQ, NKV, D = 3584, 18944, 152064, 28, 4, 128
shapes = [("model.embed_tokens.weight", (V, H))]
for l in range(a.layers):
    p = f"model.layers.{l}."
    shapes += [
        (p + "input_layernorm.weight", (H,)),
        (p + "self_attn.q_proj.weight", (NQ * D, H)), (p + "self_attn.q_proj.bias", (NQ * D,)),
        (p + "self_attn.k_proj.weight", (NKV * D, H)), (p + "self_attn.k_proj.bias", (NKV * D,)),
        (p + "self_attn.v_proj.weight", (NKV * D, H)), (p + "self_attn.v_proj.bias", (NKV * D,)),
        (p + "self_attn.o_proj.weight", (H, NQ * D)),
        (p + "post_attention_layernorm.weight", (H,)),
        (p + "mlp.gate_proj.weight", (I, H)), (p + "mlp.up_proj.weight", (I, H)),
        (p + "mlp.down_proj.weight", (H, I)),
    ]
shapes += [("model.norm.weight", (H,)), ("lm_head.weight", (V, H))]

os.makedirs(a.outdir, exist_ok=True)
limit = int(a.shard_gb * 1e9)
shards, cur, size = [], [], 0
for name, shp in shapes:
    n = 2
    for d in shp:
        n *= d
    if cur and size + n > limit:
        shards.append(cur); cur, size = [], 0
    cur.append((name, shp)); size += n
shards.append(cur)

weight_map, total = {}, 0
for i, shard in enumerate(shards):
    fn = f"model-{i + 1:05d}-of-{len(shards):05d}.safetensors"
    tensors = {name: torch.empty(shp, dtype=torch.bfloat16) for name, shp in shard}
    save_file(tensors, os.path.join(a.outdir, fn), metadata={"format": "pt"})
    for name, _ in shard:
        weight_map[name] = fn
    total += sum(t.numel() * 2 for t in tensors.values())
    print(fn, len(shard), "tensors", os.path.getsize(os.path.join(a.outdir, fn)), "bytes", flush=True)
with open(os.path.join(a.outdir, "model.safetensors.index.json"), "w") as f:
    json.dump({"metadata": {"total_size": total}, "weight_map": weight_map}, f, indent=2)
print("total", total, "bytes in", len(shards), "shards")
