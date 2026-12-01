#!/usr/bin/env bash
# native_sweep.sh — vLLM's own tiered KV offload (OffloadingConnector + TieringOffloadingSpec) in the two-round
# test (vllm_kv.py): CPU tier only (16 GB), and a 1 GB or 4 GB CPU tier in front of the filesystem tier on the
# NVMe drive (POSIX O_DIRECT, one file per block). Usage: bash native_sweep.sh CKPT OUT.jsonl
set -u
C=$1; OUT=$2; HERE=$(cd "$(dirname "$0")" && pwd); REPS=${REPS:-3}
export LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-/usr/local/cuda-12.8/lib64}
D=${FS_DIR:-/mnt/nvme1/gdsight-survey/native-fs}; mkdir -p "$D"
: > "$OUT"
for r in $(seq 1 "$REPS"); do
  for arm in ${ARMS:-cpu16 cpu1_fs cpu4_fs}; do
    sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null; rm -rf "$D"/*
    case $arm in
      cpu16)   set -- --cpu-gb 16 ;;
      cpu1_fs) set -- --cpu-gb 1 --fs-dir "$D" ;;
      cpu4_fs) set -- --cpu-gb 4 --fs-dir "$D" ;;
    esac
    "$HOME/vllm-venv/bin/python" "$HERE/vllm_kv.py" "$C" --connector native "$@" > "$OUT.$arm.r$r.log" 2>&1
    grep -h '"workload"' "$OUT.$arm.r$r.log" | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); d.update(arm='$arm', rep=$r); print(json.dumps(d))" >> "$OUT" \
      || echo "{\"arm\": \"$arm\", \"rep\": $r, \"failed\": true}" >> "$OUT"
    echo "$(date +%T) $arm r$r $(tail -1 "$OUT")"
  done
done
echo DONE
