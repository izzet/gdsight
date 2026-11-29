#!/usr/bin/env bash
# stack_c_chain2.sh — kernel 7.0 follow-ups: gds-diag with the runtime-check fix (E27b), F3 with the kernel-7.0
# tracer prefix (E29), the P2PDMA registration on-CPU profile (E30), and a clean extra vLLM 0.34 rep (E28b).
# Usage: bash stack_c_chain2.sh OUT
set -u
O=$1; mkdir -p "$O"; B=$HOME/repro/survey/bin; C=/mnt/nvme1/gdsight-survey/ckpt7b; PYV=$HOME/survey-venv/bin/python
log() { echo "$(date +%T) $*" >> "$O/chain2.log"; }
log start "$(uname -r)" "gds-diag $(git -C $HOME/repro/magnum-io log --oneline -1)"
bash $B/gdsdiag_stack.sh "$O/gdsdiag-fixed" > "$O/gdsdiag-fixed.log" 2>&1; log "E27b gds-diag (fixed runtime-check) done"
mkdir -p "$O/f3"
for r in 1 2 3; do
  sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
  $PYV $B/reg_stall.py both --gib 4 --times 2 > "$O/f3/untraced_r$r.json" 2> "$O/f3/untraced_r$r.err"
  timeout 400 bash $B/trace_cmd.sh -p $HOME/dc-prefix-wheeldmaiter -o "$O/f3/traced_r$r.pfw.gz" -- $PYV $B/reg_stall.py both --gib 4 --times 2 > "$O/f3/traced_r$r.trace.out" 2>&1
  grep -h '^{' "$O/f3/traced_r$r.log" | tail -1 > "$O/f3/traced_r$r.json"
  log "F3 r$r untraced $(python3 $B/reg_stall_summary.py "$O/f3/untraced_r$r.json" 2>&1 | cut -c1-170)"
  log "F3 r$r traced   $(python3 $B/reg_stall_summary.py "$O/f3/traced_r$r.json" 2>&1 | cut -c1-170)"
done
mkdir -p "$O/regprof"
for r in 1 2; do
  sudo -E bpftrace $B/reg_profile.bt -c "$PYV $B/reg_once.py --gib 4 --file /mnt/nvme1/gdstrace-smoke/ovh.dat" > "$O/regprof/reg_profile_p2pdma_k70_r$r.txt" 2>&1
done
log "E30 registration profile done"
mkdir -p "$O/vllm034"
PY=$HOME/vllm034-venv/bin/python REPS=1 bash $B/vllm_load_sweep.sh $C "$O/vllm034/sweep_r3.jsonl" > "$O/vllm034/log_r3" 2>&1
log "E28b vllm 0.34 extra rep done"
log ALLDONE
