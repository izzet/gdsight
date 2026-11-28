#!/usr/bin/env bash
# kvikio_sweep.sh — KvikIO read throughput over thread count x buffer registration x GDS transport.
# Untraced, cold page cache, REPS reps. The transport is chosen per run with a cufile.json copy
# (CUFILE_ENV_PATH_JSON): CFG_P2PDMA as installed, CFG_NVFS with use_pci_p2pdma set to false.
# Usage: bash kvikio_sweep.sh FILE OUT.jsonl
set -u
F=$1; OUT=$2; HERE=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-$HOME/survey-venv/bin/python}; REPS=${REPS:-3}
CFG_P2PDMA=${CFG_P2PDMA:-$HOME/repro/survey/cfg/base.json}; CFG_NVFS=${CFG_NVFS:-$HOME/repro/survey/cfg/nvfs.json}
export LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-/usr/local/cuda-12.8/lib64}
: > "$OUT"
for r in $(seq 1 "$REPS"); do
  for tr in p2pdma nvfs; do
    cfg=$CFG_P2PDMA; [ $tr = nvfs ] && cfg=$CFG_NVFS
    for th in 1 4 8 16; do
      for reg in "" --register; do
        sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
        CUFILE_ENV_PATH_JSON=$cfg "$PY" "$HERE/kvikio_read.py" --file "$F" --threads "$th" $reg \
          | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); d.update(transport='$tr', rep=$r); print(json.dumps(d))" >> "$OUT"
      done
    done
  done
done
echo DONE
