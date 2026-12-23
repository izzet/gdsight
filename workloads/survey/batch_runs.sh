#!/usr/bin/env bash
# batch_runs.sh — the cuFile batch API variants behind FINDINGS C6, one JSON line per batch size per run.
# Usage: bash batch_runs.sh OUT.jsonl
set -u
OUT=$1; HERE=$(cd "$(dirname "$0")" && pwd); B="python3 $HERE/batch_bench.py"
NVFS=${NVFS_JSON:-$HOME/repro/survey/cfg/nvfs.json}
: > "$OUT"
run() { tag=$1; shift; "$@" | python3 -c "import sys,json
for l in sys.stdin:
    if l.startswith('{'): d=json.loads(l); d['run']='$tag'; print(json.dumps(d))" >> "$OUT"; }
for op in read write; do
  run sizes_$op         $B --op $op --batches 16,32,64,128 --iters 20
  run same_twice_$op    $B --op $op --batches 128,128 --iters 10
  run new_handle_$op    $B --op $op --batches 128 --iters 10 --reuse-handle 0
  run unregistered_$op  $B --op $op --batches 16,128 --iters 10 --register 0
  run nvfs_$op          env CUFILE_ENV_PATH_JSON=$NVFS $B --op $op --batches 16,32,64,128 --iters 20
  for k in 4 8 16; do run addr_sets${k}_$op $B --op $op --batches 64 --iters $((k * 3)) --addr-sets $k; done
done
for kib in 4 32 1024; do run io${kib}k $B --op read --batches 16 --iters 10 --io-kib $kib; done
echo DONE
