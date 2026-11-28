#!/usr/bin/env bash
# kvikio_register_cost.sh — one-time reads of growing size, with and without registering the buffer,
# registration time included. Tests the guidance to read a large buffer filled once WITHOUT
# registering it. Untraced, cold page cache, KvikIO defaults, both GDS transports.
# Usage: bash kvikio_register_cost.sh FILE OUT.jsonl
set -u
F=$1; OUT=$2; HERE=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-$HOME/survey-venv/bin/python}; REPS=${REPS:-3}
CFG_P2PDMA=${CFG_P2PDMA:-$HOME/repro/survey/cfg/base.json}; CFG_NVFS=${CFG_NVFS:-$HOME/repro/survey/cfg/nvfs.json}
export LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-/usr/local/cuda-12.8/lib64}
: > "$OUT"
for r in $(seq 1 "$REPS"); do
  for tr in p2pdma nvfs; do
    cfg=$CFG_P2PDMA; [ $tr = nvfs ] && cfg=$CFG_NVFS
    for mib in 4 16 64 256 1024; do
      for reg in "" --register; do
        sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
        CUFILE_ENV_PATH_JSON=$cfg "$PY" "$HERE/kvikio_read.py" --file "$F" --bytes $((mib << 20)) $reg \
          | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); d.update(transport='$tr', rep=$r, mib=$mib); print(json.dumps(d))" >> "$OUT"
      done
    done
  done
done
echo DONE
