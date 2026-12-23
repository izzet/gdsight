#!/usr/bin/env bash
# stack_c_chain.sh — E26–E29 on driver 620 + kernel 7.0: re-checks, gds-diag sweep, vLLM 0.34 loaders, and F3
# (uprobe tracing vs a P2PDMA registration) untraced and traced. One log line per step in OUT/chain.log.
# Usage: bash stack_c_chain.sh OUT
set -u
O=$1; mkdir -p "$O"; B=$HOME/repro/survey/bin; C=/mnt/nvme1/gdsight-survey/ckpt7b
log() { echo "$(date +%T) $*" >> "$O/chain.log"; }
log start "$(uname -r)" "$(grep -oE '[0-9]+\.[0-9]+\.[0-9]+' /proc/driver/nvidia/version | head -1)"
bash $B/stack_checks.sh "$O" > "$O/e26.log" 2>&1; log "E26 re-checks done"
bash $B/gdsdiag_stack.sh "$O/gdsdiag" > "$O/gdsdiag.log" 2>&1; log "E27 gds-diag done"
mkdir -p "$O/vllm034"
PY=$HOME/vllm034-venv/bin/python REPS=2 bash $B/vllm_load_sweep.sh $C "$O/vllm034/sweep.jsonl" > "$O/vllm034/log" 2>&1
PY=$HOME/vllm034-venv/bin/python REPS=2 ARMS="it_cufile" bash $B/vllm_it_sweep.sh $C "$O/vllm034/it.jsonl" >> "$O/vllm034/log" 2>&1
log "E28 vllm 0.34 done"
mkdir -p "$O/f3"; PYV=$HOME/survey-venv/bin/python
for r in 1 2 3; do
  sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
  $PYV $B/reg_stall.py both --gib 4 --times 2 > "$O/f3/untraced_r$r.json" 2> "$O/f3/untraced_r$r.err"
  bash $B/trace_cmd.sh -p $HOME/dc-prefix-wheel -o "$O/f3/traced_r$r.pfw.gz" -- $PYV $B/reg_stall.py both --gib 4 --times 2 > "$O/f3/traced_r$r.trace.out" 2>&1
  grep -h '^{' "$O/f3/traced_r$r.log" | tail -1 > "$O/f3/traced_r$r.json" 2>/dev/null
  log "F3 r$r untraced $(python3 $B/reg_stall_summary.py "$O/f3/untraced_r$r.json" 2>&1 | cut -c1-160)"
  log "F3 r$r traced   $(python3 $B/reg_stall_summary.py "$O/f3/traced_r$r.json" 2>&1 | cut -c1-160)"
done
log ALLDONE
