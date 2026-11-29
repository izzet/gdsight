#!/usr/bin/env bash
# stack_checks.sh — E23/E24: the E19–E21 re-checks on whatever driver/kernel is running, in one go.
# Usage: bash stack_checks.sh OUTDIR
set -u
D=$1; mkdir -p "$D"; B=$HOME/repro/survey/bin; cd "$D"
{ uname -r; grep -oE "[0-9]+\.[0-9]+\.[0-9]+" /proc/driver/nvidia/version | head -1; cat /proc/driver/nvidia-fs/version | head -1; } > stack.txt
REPS=2 bash $B/drv_stream_runs.sh stream.jsonl > /dev/null 2> stream.err; echo "$(date +%T) stream done"
C=/mnt/nvme1/gdsight-survey/ckpt7b
REPS=2 ARMS="none gds_0x7 gds_0xF" bash $B/lmc_runs.sh $C lmc.jsonl
REPS=2 ARMS="gds_0x7 gds_0xF" TAG=_cf120 LMC_LD=/usr/local/cuda-13.5/targets/x86_64-linux/lib CUFILE_ENV_PATH_JSON=$HOME/driver-upgrade/cufile-1.20-p2pdma.json bash $B/lmc_runs.sh $C lmc.jsonl
bash $B/drv_checks.sh "$D"
echo ALLDONE
