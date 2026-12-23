#!/usr/bin/env bash
# drv_checks.sh — E21: re-run the driver- and cuFile-dependent survey measurements on the current driver.
#   reg:   F2/O1 cuFileBufRegister cost (KvikIO memory_register, reg_once.py), 1 and 4 GiB, P2PDMA and nvidia-fs
#   vllm:  F2 vLLM 7B "Loading weights took" (vllm_load_sweep.sh: fastsafetensors as shipped / no registration / safetensors)
#   batch: C6 first-batch slot cost (batch_bench.py) for cuFile 1.13 and 1.20
#   open:  O5 cuFileDriverOpen cost (cufile_open_time) for cuFile 1.13 and 1.20, both transports
# Usage: bash drv_checks.sh OUTDIR [steps...]   (default steps: reg vllm batch open)
set -u
D=$1; shift; mkdir -p "$D"; HERE=$(cd "$(dirname "$0")" && pwd)
STEPS=${*:-reg vllm batch open}; REPS=${REPS:-3}
DRV=$(grep -oE '[0-9]+\.[0-9]+\.[0-9]+' /proc/driver/nvidia/version | head -1)
CFG=$HOME/repro/survey/cfg; L120=/usr/local/cuda-13.5/targets/x86_64-linux/lib
C120_P=$HOME/driver-upgrade/cufile-1.20-p2pdma.json; C120_N=/usr/local/cuda-13.5/gds/cufile.json
F=/mnt/nvme1/gdsight-survey/stream_async.dat
drop() { sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null; }
tag() { python3 -c "import json,sys
for l in sys.stdin:
    l=l.strip()
    if l.startswith('{'): d=json.loads(l); d.update($1); d['driver']='$DRV'; print(json.dumps(d))"; }
for s in $STEPS; do case $s in
reg)
  for r in $(seq 1 "$REPS"); do for tr in p2pdma nvfs; do for gib in 1 4; do
    cfg=$CFG/base.json; [ $tr = nvfs ] && cfg=$CFG/nvfs.json
    dur=$(CUFILE_ENV_PATH_JSON=$cfg "$HOME/survey-venv/bin/python" "$HERE/reg_once.py" --gib $gib --file $F 2>/dev/null | awk '/REG_END/{print $4}')
    echo "{\"step\": \"reg\", \"transport\": \"$tr\", \"gib\": $gib, \"rep\": $r, \"reg_s\": ${dur:-null}, \"driver\": \"$DRV\"}" >> "$D/e21_reg.jsonl"
  done; done; done; cat "$D/e21_reg.jsonl" ;;
vllm)
  REPS=${VREPS:-2} bash "$HERE/vllm_load_sweep.sh" /mnt/nvme1/gdsight-survey/ckpt7b "$D/e21_vllm.jsonl" ;;
batch)
  for v in 113 120; do
    if [ $v = 113 ]; then envs=(); lib=/usr/local/cuda-12.8/lib64/libcufile.so.0; else envs=(CUFILE_ENV_PATH_JSON=$C120_P); lib=$L120/libcufile.so.0; fi
    for op in read write; do
      env "${envs[@]}" python3 "$HERE/batch_bench.py" --op $op --batches 16,32,64,128 --iters 20 --lib $lib \
        | tag "dict(step='batch', cufile='$v', op='$op')" >> "$D/e21_batch.jsonl"
    done
  done; tail -4 "$D/e21_batch.jsonl" ;;
open)
  for r in $(seq 1 "$REPS"); do for v in 113 120; do for tr in p2pdma nvfs; do
    if [ $v = 113 ]; then cfg=$CFG/base.json; [ $tr = nvfs ] && cfg=$CFG/nvfs.json; envs=(CUFILE_ENV_PATH_JSON=$cfg LD_LIBRARY_PATH=/usr/local/cuda-12.8/lib64)
    else cfg=$C120_P; [ $tr = nvfs ] && cfg=$C120_N; envs=(CUFILE_ENV_PATH_JSON=$cfg LD_LIBRARY_PATH=$L120:/usr/local/cuda-12.8/lib64); fi
    env "${envs[@]}" "$HERE/cufile_open_time" | tag "dict(step='open', cufile='$v', transport='$tr', rep=$r)" >> "$D/e21_open.jsonl"
  done; done; done; cat "$D/e21_open.jsonl" ;;
esac; done
echo DONE
