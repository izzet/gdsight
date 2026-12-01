#!/usr/bin/env bash
# lmc_trace.sh — trace an LMCache MP server (GDS L1 tier) under GDSight while a vLLM client sends the same
# prompts twice (vllm_kv.py), then stop the server with SIGINT so it exits normally and the trace is written.
# Usage: bash lmc_trace.sh OUT.pfw.gz [CUFILE_JSON]
set -u
OUT=$1; CFG=${2:-}; HERE=$(cd "$(dirname "$0")" && pwd)
V=$HOME/vllm-venv/bin; C=${CKPT:-/mnt/nvme1/gdsight-survey/ckpt7b}; G=${GDS_DIR:-/mnt/nvme1/gdsight-survey/lmcache-gds}
export LD_LIBRARY_PATH=${LMC_LD:-/usr/local/cuda-12.8/lib64}   # LMC_LD: directory the server's libcufile.so resolves from
[ -n "$CFG" ] && export CUFILE_ENV_PATH_JSON=$CFG
LOG=${OUT%.pfw.gz}.log
TIMEOUT=900 bash "$HERE/trace_cmd.sh" -p "${PREFIX:-$HOME/dc-prefix-p2pdma}" -o "$OUT" -- \
  "$V/lmcache" server --port 5555 --chunk-size 256 --l1-size-gb 16 --gds-l1-path "$G" --eviction-policy LRU \
  > "${OUT%.pfw.gz}.wrapper.txt" 2>&1 &
W=$!
for i in $(seq 1 120); do grep -q "Starting LMCache HTTP server" "$LOG" 2>/dev/null && break; sleep 1; done; sleep 4
"$V/python" "$HERE/vllm_kv.py" "$C" --connector lmcache 2>/dev/null | grep vllm_kv > "${OUT%.pfw.gz}.client.json"
cat "${OUT%.pfw.gz}.client.json"
sleep 2
S=$(pgrep -f "^$V/python3? $V/lmcache server" | head -1)
echo "stopping server pid $S"; kill -INT "$S" 2>/dev/null
wait "$W"; cat "${OUT%.pfw.gz}.wrapper.txt"; ls -la "$OUT"
