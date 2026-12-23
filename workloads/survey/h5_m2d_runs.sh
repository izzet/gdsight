#!/usr/bin/env bash
# h5_m2d_runs.sh — F5 prototype A/B: one H5Dread of a whole dataset with the stock stack (HDF5 2.3.0 + hpc-io vfd-gds
# 1.0.3), the VFD pointer fix only (ptr), and HDF5 MEM_COPY_2D + VFD (m2d); destinations GPU (gds) and host (gdshost),
# plus the default-driver host baseline (sec2). Cold page cache per run, every element verified (H5R_FULLCHECK=1).
# Usage: bash h5_m2d_runs.sh OUT.jsonl  (env: REPS=3 SETS="small big" VARIANTS="h523 ptr m2d" RDCC=default)
set -u
OUT=$1; B=$HOME/repro/survey/bin; export H5R_FULLCHECK=1
run() { sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
  "$B/h5_gpu_read_$1" "$2" "${RDCC:-default}" "$3" 2>&1 | grep h5_gpu_read | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); d.update(variant='$1', set='$4', rep=$5); print(json.dumps(d))" >> "$OUT" \
    || echo "{\"variant\": \"$1\", \"file\": \"$2\", \"driver\": \"$3\", \"failed\": true}" >> "$OUT"; tail -1 "$OUT"; }
for r in $(seq 1 "${REPS:-3}"); do
  for set in ${SETS:-small big}; do
    D=/mnt/nvme1/gdsight-survey/h5small; FILES="chunk256k rowchunk"
    [ "$set" = big ] && D=/mnt/nvme1/gdsight-survey/h5 && FILES="chunk256k chunk4m rowchunk contig"
    for f in $FILES; do
      run h523 "$D/$f.h5" sec2 "$set" "$r"
      for v in ${VARIANTS:-h523 ptr m2d}; do for m in gds gdshost; do run "$v" "$D/$f.h5" "$m" "$set" "$r"; done; done
    done
  done
done
echo DONE
