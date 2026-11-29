#!/usr/bin/env bash
# kvbm_trace.sh — trace one vLLM + KVBM run (small host tier in front of a disk tier) with GDSight.
# KVBM's NIXL GDS_MT plugin loads the CUDA toolkit libcufile, so the default (system) tracer applies.
# Usage: bash kvbm_trace.sh CKPT OUT.pfw.gz [CUFILE_JSON]
set -u
C=$1; OUT=$2; HERE=$(cd "$(dirname "$0")" && pwd)
[ -n "${3:-}" ] && export CUFILE_ENV_PATH_JSON=$3
D=${DISK_DIR:-/mnt/nvme1/gdsight-survey/kvbm-disk}; mkdir -p "$D"; rm -rf "$D"/*
export LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-/usr/local/cuda-12.8/lib64} VLLM_ENABLE_V1_MULTIPROCESSING=0 \
       DYN_KVBM_CPU_CACHE_GB=${CPU_GB:-4} DYN_KVBM_DISK_CACHE_GB=${DISK_GB:-32} DYN_KVBM_DISK_CACHE_DIR=$D
TIMEOUT=${TIMEOUT:-900} bash "$HERE/trace_cmd.sh" -o "$OUT" -- \
  "$HOME/vllm-venv/bin/python" "$HERE/vllm_kv.py" "$C" --connector kvbm
