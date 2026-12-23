#!/usr/bin/env bash
# sgl_stall_stacks.sh — sample the SGLang scheduler's Python stacks during the pause at the start of round 2
# (sgl_kv.py --seq2 with the NIXL storage tier). Waits for round 1's last prefill in the log, then dumps every
# thread of every sglang process with py-spy, 6 times, 1 s apart. Usage: bash sgl_stall_stacks.sh CKPT OUTDIR [PLUGIN]
set -u
C=$1; O=$2; PL=${3:-GDS_MT}; HERE=$(cd "$(dirname "$0")" && pwd); mkdir -p "$O"
D=${HICACHE_DIR:-/mnt/nvme1/gdsight-survey/hicache}; rm -rf "$D"/*
export LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-/usr/local/cuda-12.8/lib64} SGL_LOG=info \
       SGLANG_HICACHE_NIXL_BACKEND_PLUGIN=$PL SGLANG_HICACHE_NIXL_BACKEND_STORAGE_DIR=$D
"$HOME/sglang-venv/bin/python" "$HERE/sgl_kv.py" "$C" --seq2 > "$O/run.log" 2>&1 &
P=$!
until grep -q "#new-token: 1024" "$O/run.log" 2>/dev/null || ! kill -0 $P 2>/dev/null; do sleep 0.2; done
for i in 1 2 3 4 5 6; do
  for pid in $(pgrep -f "sglang::scheduler|sgl_kv.py" ); do
    echo "=== t=$i pid=$pid $(ps -o comm= -p $pid)"; sudo "$HOME/sglang-venv/bin/py-spy" dump --pid $pid 2>&1 | head -120
  done > "$O/stacks_$i.txt"
  sleep 1
done
wait $P; grep sgl_kv "$O/run.log" | tail -1
