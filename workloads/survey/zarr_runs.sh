#!/usr/bin/env bash
# zarr_runs.sh — E9: whole-array Zarr reads into GPU memory (zarrgpu, gdsstore, zk) and host memory (host), cold
# page cache, every element checked. Usage: bash zarr_runs.sh OUT.jsonl (env: REPS=3 MODES="host zarrgpu gdsstore zk")
set -u
OUT=$1; D=/mnt/nvme1/gdsight-survey/zarr; P=$HOME/zarr-venv/bin/python; S=$HOME/repro/survey/bin/zarr_gpu_read.py
cd /tmp
for r in $(seq 1 "${REPS:-3}"); do for z in $D/*.zarr; do for m in ${MODES:-host zarrgpu gdsstore zk}; do
  sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
  timeout 1200 $P $S read $z --mode $m --check ${WARM:-} > $OUT.last.log 2>&1
  grep -h '^{' $OUT.last.log | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); d.update(rep=$r); print(json.dumps(d))" >> $OUT \
    || { echo "{\"path\": \"$(basename $z)\", \"mode\": \"$m\", \"rep\": $r, \"failed\": true, \"err\": $(tail -1 $OUT.last.log | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()[-300:]))')}" >> $OUT; }
  tail -1 $OUT | cut -c1-220
done; done; done
echo DONE
