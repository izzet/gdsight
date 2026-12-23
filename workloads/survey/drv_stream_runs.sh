#!/usr/bin/env bash
# drv_stream_runs.sh — E19: F4's stream-flag microbenchmark (stream_async_bench.py) on the current driver, for the
# cuFile versions given, so the finding can be checked against a newer driver and cuFile.
# Usage: bash drv_stream_runs.sh OUT.jsonl        env: REPS (3), PY (~/vllm-venv/bin/python)
#   VARIANTS: space-separated name=libdir:cufile.json ("-" libdir = default resolution, "-" json = /etc/cufile.json)
set -u
OUT=$1; HERE=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-$HOME/vllm-venv/bin/python}; REPS=${REPS:-3}
VARIANTS=${VARIANTS:-"cufile113=-:- cufile120=/usr/local/cuda-13.5/targets/x86_64-linux/lib:$HOME/driver-upgrade/cufile-1.20-p2pdma.json"}
DRV=$(sed -n 's/.*Kernel Module for x86_64 *\([0-9.]*\).*/\1/p' /proc/driver/nvidia/version)
: > "$OUT"
for r in $(seq 1 "$REPS"); do
  for v in $VARIANTS; do
    name=${v%%=*}; spec=${v#*=}; lib=${spec%%:*}; cfg=${spec#*:}
    for fl in 0x7 -1 0xF; do
      env_lib=(); [ "$lib" != - ] && env_lib=(LD_LIBRARY_PATH="$lib")
      env_cfg=(); [ "$cfg" != - ] && env_cfg=(CUFILE_ENV_PATH_JSON="$cfg")
      env "${env_lib[@]}" "${env_cfg[@]}" "$PY" "$HERE/stream_async_bench.py" --flags "$fl" \
        | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); d.update(variant='$name', rep=$r, driver='$DRV'); print(json.dumps(d))" >> "$OUT"
    done
  done
done
cat "$OUT"
