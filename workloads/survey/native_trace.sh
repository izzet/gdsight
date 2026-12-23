#!/usr/bin/env bash
# native_trace.sh — trace one vLLM run with its native tiered offload (CPU tier + filesystem tier) under GDSight.
# The filesystem tier does POSIX O_DIRECT I/O between the CPU tier and one file per block; the system tracer
# records its preads/pwrites and the NVMe commands. Usage: bash native_trace.sh CKPT OUT.pfw.gz CPU_GB
set -u
C=$1; OUT=$2; GB=${3:-4}; HERE=$(cd "$(dirname "$0")" && pwd)
D=${FS_DIR:-/mnt/nvme1/gdsight-survey/native-fs}; mkdir -p "$D"; rm -rf "$D"/*
export LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-/usr/local/cuda-12.8/lib64}
TIMEOUT=${TIMEOUT:-900} bash "$HERE/trace_cmd.sh" -o "$OUT" -- \
  "$HOME/vllm-venv/bin/python" "$HERE/vllm_kv.py" "$C" --connector native --cpu-gb "$GB" --fs-dir "$D"
