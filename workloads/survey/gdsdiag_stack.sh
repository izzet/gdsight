#!/usr/bin/env bash
# gdsdiag_stack.sh — run gds-diag on the current driver/kernel stack, as a user of each CUDA version would see it.
# For each view, /usr/local/cuda and /etc/cufile.json point at that CUDA's toolkit and a P2PDMA-enabled cufile.json
# (the 12.8 one we use, or a 13.5 copy with the same two keys set), then:
#   static subcommands: post-install, config-audit, mount-check, all, support-matrix --live (text and --json)
#   runtime-check on gdsio GPU-direct (-x 0) and CPU-only (-x 1) reads, plain and --kernel-trace, REPS reps
# Alternatives are restored to the 12.8 view at the end (and on exit).
# Usage: bash gdsdiag_stack.sh OUTDIR [views...]   (default views: cuda128 cuda135)
set -uo pipefail
D=$1; shift; mkdir -p "$D"; VIEWS=${*:-cuda128 cuda135}; REPS=${REPS:-2}
GD=${GD:-$HOME/repro/magnum-io/gds-diag}; S=${S:-/mnt/nvme1/gdstrace-smoke}
C135=$HOME/driver-upgrade/cufile-1.20-p2pdma.json
restore() { sudo update-alternatives --set cuda /usr/local/cuda-12.8 >/dev/null; sudo update-alternatives --set cufile.json /usr/local/cuda-12.8/gds/cufile.json >/dev/null; }
trap restore EXIT
sudo update-alternatives --install /etc/cufile.json cufile.json "$C135" 1 >/dev/null 2>&1
{ uname -r; grep -oE '[0-9]+\.[0-9]+\.[0-9]+' /proc/driver/nvidia/version | head -1; head -1 /proc/driver/nvidia-fs/version 2>/dev/null || echo "nvidia-fs not loaded"; git -C "$GD" log --oneline -1; } > "$D/stack.txt"
echo 1 | sudo tee /sys/module/nvidia_fs/parameters/rw_stats_enabled >/dev/null 2>&1
[ -f "$S/ovh.dat" ] || { mkdir -p "$S"; dd if=/dev/urandom of="$S/ovh.dat" bs=1M count=1024 status=none; }
cd "$GD"
for v in $VIEWS; do
  case $v in
    cuda128) CU=/usr/local/cuda-12.8; CFG=/usr/local/cuda-12.8/gds/cufile.json ;;
    cuda135) CU=/usr/local/cuda-13.5; CFG=$C135 ;;
  esac
  sudo update-alternatives --set cuda "$CU" >/dev/null && sudo update-alternatives --set cufile.json "$CFG" >/dev/null
  O=$D/$v; mkdir -p "$O"
  echo "$(date +%T) view $v: cuda -> $(readlink -f /usr/local/cuda), cufile.json -> $(readlink -f /etc/cufile.json)" | tee -a "$D/run.log"
  export LD_LIBRARY_PATH=$CU/targets/x86_64-linux/lib PATH=$CU/bin:$CU/gds/tools:/usr/sbin:/usr/bin:/sbin:/bin
  for sc in post-install config-audit mount-check all support-matrix; do
    args=(); case $sc in mount-check|all) args=("$S");; support-matrix) args=(--live);; esac
    sudo -E python3 gds-diag.py $sc "${args[@]}" -v > "$O/$sc.txt" 2>&1; rc=$?
    sudo -E python3 gds-diag.py $sc "${args[@]}" --json > "$O/$sc.json" 2> "$O/$sc.json.err"
    echo "$(date +%T) $v $sc exit=$rc" | tee -a "$D/run.log"
  done
  G=$CU/gds/tools/gdsio
  for r in $(seq 1 "$REPS"); do
    for x in 0 1; do
      name=gdsio_gpu_direct; [ $x = 1 ] && name=gdsio_cpu_only
      for mode in plain ktrace; do
        sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
        f=$O/rc_${name}_${mode}_r$r
        if [ $mode = plain ]; then
          python3 gds-diag.py runtime-check --json --path "$S" -- $G -f $S/ovh.dat -d 0 -w 1 -s 1G -i 1M -x $x -I 0 > "$f.json" 2> "$f.err"
        else
          sudo -E python3 gds-diag.py runtime-check --json --kernel-trace --path "$S" -- $G -f $S/ovh.dat -d 0 -w 1 -s 1G -i 1M -x $x -I 0 > "$f.json" 2> "$f.err"
        fi
        rc=$?
        verdict=$(python3 -c "import json,sys
try:
    d=json.load(open('$f.json')); r=d.get('results') or d.get('checks') or []
    print(d.get('verdict') or next((c.get('status','')+': '+c.get('summary', c.get('message',''))[:90] for c in r if 'runtime' in str(c).lower()), '?'))
except Exception as e: print('unparsed', e)" 2>/dev/null)
        echo "$(date +%T) $v $name $mode r$r exit=$rc $verdict" | tee -a "$D/run.log"
      done
    done
  done
  for x in 0 1; do
    name=gdsio_gpu_direct; [ $x = 1 ] && name=gdsio_cpu_only
    sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
    sudo -E python3 gds-diag.py runtime-check --kernel-trace --path "$S" -- $G -f $S/ovh.dat -d 0 -w 1 -s 1G -i 1M -x $x -I 0 > "$O/rc_${name}_ktrace.txt" 2>&1
  done
done
echo DONE | tee -a "$D/run.log"
