#!/usr/bin/env bash
# h5_3d_runs.sh — E11: 3-D chunked datasets read whole into GPU memory, stock vs patched (m2d), and the default
# driver into host memory; cold cache, every element verified. Usage: bash h5_3d_runs.sh OUT.jsonl (env REPS=3)
set -u
OUT=$1; B=$HOME/repro/survey/bin; D=/mnt/nvme1/gdsight-survey/h5_3d; export H5R_FULLCHECK=1
for r in $(seq 1 "${REPS:-3}"); do for f in $D/*.h5; do for vm in h523:sec2 h523:gds m2d:gds h523:gdshost m2d:gdshost; do
  v=${vm%:*}; m=${vm#*:}; sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
  timeout 900 $B/h5_gpu_read_$v $f default $m 2>&1 | grep h5_gpu_read | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); d.update(variant='$v', set='3d', rep=$r); print(json.dumps(d))" >> $OUT \
    || echo "{\"variant\": \"$v\", \"file\": \"$(basename $f)\", \"driver\": \"$m\", \"rep\": $r, \"failed\": true}" >> $OUT
  tail -1 $OUT | cut -c1-230
done; done; done
echo DONE
