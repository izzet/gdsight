#!/usr/bin/env bash
# h5_write_runs.sh — write side of F5: one H5Dwrite of a whole 2-D float32 dataset from GPU memory (gds), host
# memory through the GDS VFD (gdshost) or host memory with the default driver (sec2), stock (h523) vs patched (m2d)
# HDF5 + VFD, several chunk shapes. Each write is verified by reading back with the default driver.
# Usage: bash h5_write_runs.sh OUT.jsonl  (env: REPS=3 N=8192 SHAPES="256:256 1024:1024 64:8192 0:0")
set -u
OUT=$1; B=$HOME/repro/survey/bin; D=/mnt/nvme1/gdsight-survey/h5w; mkdir -p $D; N=${N:-8192}
for r in $(seq 1 "${REPS:-3}"); do for sh in ${SHAPES:-256:256 1024:1024 64:8192 0:0}; do
  cr=${sh%:*}; cc=${sh#*:}
  for vm in h523:sec2 h523:gds m2d:gds h523:gdshost m2d:gdshost; do v=${vm%:*}; m=${vm#*:}
    sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
    timeout 900 $B/h5_gpu_write_$v $D/w_${v}_$m.h5 $N $N $cr $cc $m 2>&1 | grep h5_gpu_write | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); d.update(variant='$v', rep=$r); print(json.dumps(d))" >> $OUT \
      || echo "{\"variant\": \"$v\", \"driver\": \"$m\", \"chunk\": [$cr, $cc], \"rep\": $r, \"failed\": true}" >> $OUT
    tail -1 $OUT | cut -c1-260
    rm -f $D/w_${v}_$m.h5
  done; done; done
echo DONE
