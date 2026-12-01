#!/usr/bin/env bash
# vllm_load_sweep.sh — vLLM engine start on a local checkpoint: fastsafetensors as shipped, fastsafetensors
# without buffer registration (no_register/sitecustomize.py), and vLLM's default safetensors loader, on both
# GDS transports (cufile.json copy via CUFILE_ENV_PATH_JSON), cold page cache, REPS reps.
# Usage: bash vllm_load_sweep.sh CKPT OUT.jsonl
set -u
C=$1; OUT=$2; HERE=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-$HOME/vllm-venv/bin/python}; REPS=${REPS:-3}
CFG_P2PDMA=${CFG_P2PDMA:-$HOME/repro/survey/cfg/base.json}; CFG_NVFS=${CFG_NVFS:-$HOME/repro/survey/cfg/nvfs.json}
: > "$OUT"
for r in $(seq 1 "$REPS"); do
  for tr in p2pdma nvfs; do
    cfg=$CFG_P2PDMA; [ $tr = nvfs ] && cfg=$CFG_NVFS
    for arm in fst fst_noreg safetensors; do
      fmt=fastsafetensors; pp=; [ $arm = safetensors ] && fmt=safetensors; [ $arm = fst_noreg ] && pp=$HERE/no_register
      sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
      CUFILE_ENV_PATH_JSON=$cfg PYTHONPATH=$pp "$PY" "$HERE/vllm_load.py" "$C" --load-format $fmt 2>"$OUT.$tr.$arm.r$r.err" \
        | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); d.update(transport='$tr', arm='$arm', rep=$r); print(json.dumps(d))" >> "$OUT"
      echo "$(date +%T) $tr $arm r$r $(tail -1 "$OUT")"
    done
  done
done
echo DONE
