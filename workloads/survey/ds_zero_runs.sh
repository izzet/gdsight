#!/usr/bin/env bash
# ds_zero_runs.sh — ZeRO-3 NVMe param offload, aio vs GDS (DeepSpeed aio.use_gds), REPS runs each, cold cache.
# Usage: bash ds_zero_runs.sh OUT.jsonl  (env: REPS=3 ARMS="aio gds" EXTRA="--layers 16 --steps 6")
set -u
OUT=$1; B=$HOME/repro/survey/bin; export CUDA_HOME=/usr/local/cuda-12.8 PATH=/usr/local/cuda-12.8/bin:$PATH
mkdir -p $HOME/repro/survey/e4 && cd $HOME/repro/survey/e4
for r in $(seq 1 "${REPS:-3}"); do for arm in ${ARMS:-aio gds}; do
  rm -rf /mnt/nvme1/gdsight-survey/ds/swap local_cufile.json; sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
  F=""; [ $arm = gds ] && F=--gds
  timeout 1200 $HOME/ds-venv/bin/python $B/ds_zero_offload.py /mnt/nvme1/gdsight-survey/ds/swap $F ${EXTRA:---layers 16 --steps 6} > $OUT.$arm.r$r.log 2>&1
  grep -h '^{' $OUT.$arm.r$r.log | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); d.update(arm='$arm', rep=$r); print(json.dumps(d))" >> $OUT \
    || echo "{\"arm\": \"$arm\", \"rep\": $r, \"failed\": true}" >> $OUT
  tail -1 $OUT | cut -c1-200
done; done
echo DONE
