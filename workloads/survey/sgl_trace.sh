#!/usr/bin/env bash
# sgl_trace.sh — trace one SGLang HiCache run (sgl_kv.py) with the NIXL storage tier under GDSight.
# NIXL's GDS plugins run on PyTorch's wheel libcufile in this process (FINDINGS O4), so the wheel tracer is used;
# /var/lib/gdsight/libcufile-wheel.so must point at the SGLang venv's copy.
# Usage: bash sgl_trace.sh CKPT OUT.pfw.gz PLUGIN
set -u
C=$1; OUT=$2; PL=${3:-GDS_MT}; HERE=$(cd "$(dirname "$0")" && pwd)
D=${HICACHE_DIR:-/mnt/nvme1/gdsight-survey/hicache}; mkdir -p "$D"; rm -rf "$D"/*
export LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-/usr/local/cuda-12.8/lib64} SGLANG_HICACHE_NIXL_BACKEND_PLUGIN=$PL \
       SGLANG_HICACHE_NIXL_BACKEND_STORAGE_DIR=$D
TIMEOUT=${TIMEOUT:-600} bash "$HERE/trace_cmd.sh" -p "${PREFIX:-$HOME/dc-prefix-wheel}" -o "$OUT" -- \
  "$HOME/sglang-venv/bin/python" "$HERE/sgl_kv.py" "$C" ${SGL_ARGS:-}
