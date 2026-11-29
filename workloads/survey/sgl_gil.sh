#!/usr/bin/env bash
# sgl_gil.sh — which SGLang scheduler thread holds the GIL during the pause at the start of round 2.
# Runs sgl_kv.py --seq2 (NIXL storage tier), waits for round 1's last prefill, then py-spy records the scheduler
# for DUR seconds, all threads, once with only GIL-holding samples (--gil) and once with all samples.
# Usage: bash sgl_gil.sh CKPT OUTDIR [PLUGIN]
set -u
C=$1; O=$2; PL=${3:-GDS_MT}; DUR=${DUR:-6}; HERE=$(cd "$(dirname "$0")" && pwd); mkdir -p "$O"
D=${HICACHE_DIR:-/mnt/nvme1/gdsight-survey/hicache}; rm -rf "$D"/*
[ "${DROP:-0}" = 1 ] && { sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null; }   # cold page cache, as the sweeps
export LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-/usr/local/cuda-12.8/lib64} SGL_LOG=info \
       SGLANG_HICACHE_NIXL_BACKEND_PLUGIN=$PL SGLANG_HICACHE_NIXL_BACKEND_STORAGE_DIR=$D
"$HOME/sglang-venv/bin/python" "$HERE/sgl_kv.py" "$C" --seq2 > "$O/run.log" 2>&1 &
P=$!
until grep -q "#new-token: 1024" "$O/run.log" 2>/dev/null || ! kill -0 $P 2>/dev/null; do sleep 0.2; done
S=$(pgrep -f "sglang::scheduler" | head -1)
sudo "$HOME/sglang-venv/bin/py-spy" record --pid "$S" --duration "$DUR" --rate 200 --threads --gil --nonblocking \
  --format raw -o "$O/gil.txt" > "$O/pyspy_gil.log" 2>&1 &
sudo "$HOME/sglang-venv/bin/py-spy" record --pid "$S" --duration "$DUR" --rate 200 --threads --idle --nonblocking \
  --format raw -o "$O/all.txt" > "$O/pyspy_all.log" 2>&1
wait
grep sgl_kv "$O/run.log" | tail -1
