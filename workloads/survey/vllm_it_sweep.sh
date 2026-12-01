#!/usr/bin/env bash
# vllm_it_sweep.sh — E12: vLLM engine start on a local checkpoint with InstantTensor (vllm --load-format
# instanttensor; INSTANTTENSOR_BACKEND = CUFILE (GDS), URING, AIO, MMAP) against vLLM's default safetensors loader
# and fastsafetensors (F2), on both GDS transports, cold page cache.
# Usage: bash vllm_it_sweep.sh CKPT OUT.jsonl  (env: REPS=3 TRANSPORTS="p2pdma nvfs" ARMS="...")
set -u
C=$1; OUT=$2; HERE=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-$HOME/vllm-venv/bin/python}
CFG_P2PDMA=${CFG_P2PDMA:-$HOME/repro/survey/cfg/base.json}; CFG_NVFS=${CFG_NVFS:-$HOME/repro/survey/cfg/nvfs.json}
for r in $(seq 1 "${REPS:-3}"); do for tr in ${TRANSPORTS:-p2pdma nvfs}; do
  cfg=$CFG_P2PDMA; [ $tr = nvfs ] && cfg=$CFG_NVFS
  for arm in ${ARMS:-safetensors fastsafetensors it_cufile it_uring it_aio it_mmap}; do
    fmt=$arm; be=; case $arm in it_*) fmt=instanttensor; be=$(echo ${arm#it_} | tr a-z A-Z);; esac
    [ $tr = nvfs ] && [ "$arm" != fastsafetensors ] && [ "$arm" != it_cufile ] && continue  # transport only matters for cuFile arms
    sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
    env CUFILE_ENV_PATH_JSON=$cfg ${be:+INSTANTTENSOR_BACKEND=$be} "$PY" "$HERE/vllm_load.py" "$C" --load-format $fmt 2>"$OUT.$tr.$arm.r$r.err" \
      | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); d.update(transport='$tr', arm='$arm', backend='$be', rep=$r); print(json.dumps(d))" >> "$OUT" \
      || echo "{\"transport\": \"$tr\", \"arm\": \"$arm\", \"rep\": $r, \"failed\": true}" >> "$OUT"
    echo "$(date +%T) $tr $arm r$r $(tail -1 "$OUT" | cut -c1-200)"
  done
done; done
echo DONE
