#!/usr/bin/env bash
# trace_cmd.sh — trace one command with a GDSight tracer install and save the trace, cold page cache.
#
# Usage: bash tools/trace_cmd.sh [-p PREFIX] -o OUT.pfw.gz -- CMD [ARGS...]
#   -p  tracer install (default ~/dc-prefix-p2pdma; ~/dc-prefix-wheel for pip-installed libraries
#       that load the libcufile from the nvidia-cufile-cu12 wheel, see cufile_wheel.bpf.c)
#   -o  where to copy the trace
# Prints the run log path and the trace path. Runs as the calling user; needs sudo for the cache drop,
# /var/run/datacrumbs and the tracer's capabilities.
set -uo pipefail
PREFIX=$HOME/dc-prefix-p2pdma; OUT=
while getopts "p:o:" o; do case $o in p) PREFIX=$OPTARG;; o) OUT=$OPTARG;; *) exit 2;; esac; done
shift $((OPTIND - 1)); [ "${1:-}" = "--" ] && shift
[ -n "$OUT" ] && [ $# -gt 0 ] || { sed -n '2,10p' "$0"; exit 2; }
[ -x "$PREFIX/sbin/datacrumbs" ] || { echo "no tracer at $PREFIX"; exit 1; }
TRACEROOT=${TRACEROOT:-/mnt/nvme1/gdstrace-smoke/dc-traces}

export SLURM_JOB_ID=${SLURM_JOB_ID:-} LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-}  # the setup script reads both
sudo mkdir -p /var/run/datacrumbs && sudo chown "$(id -un):$(id -gn)" /var/run/datacrumbs
# Without a job ID the tracer reuses the run ID in datacrumbs.runid; one left by an interrupted run makes the
# new trace collide with an old file and be lost. Clear it when no tracer server is running.
pgrep -x datacrumbs >/dev/null || rm -f /var/run/datacrumbs/datacrumbs.runid
export PATH=$PREFIX/sbin:$PREFIX/bin:$PATH
source "$PREFIX/bin/datacrumbs_setup" >/dev/null 2>&1
ulimit -c 0
sudo setcap cap_sys_admin,cap_bpf,cap_perfmon,cap_dac_read_search+ep "$PREFIX/sbin/datacrumbs" 2>/dev/null

sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null
mark=$(mktemp); sleep 1
LOG=${OUT%.pfw.gz}.log
# setsid: datacrumbs_run's cleanup kills by process group; keep it away from the caller.
# datacrumbs_run runs --app without a shell, so shell quoting (printf %q escapes commas, spaces, quotes) would
# reach the program as literal backslashes. Run the command from a generated script instead: bash interprets
# the quoting there, the script starts in the caller's directory, and exec keeps the traced process ID.
app=$(mktemp --suffix=.sh "${TMPDIR:-/tmp}/trace_cmd.XXXXXX")
{ echo '#!/usr/bin/env bash'; printf 'cd %q || exit 1\n' "$PWD"; printf 'exec'; printf ' %q' "$@"; echo; } > "$app"
chmod +x "$app"
setsid timeout "${TIMEOUT:-600}" datacrumbs_run --app "$app" > "$LOG" 2>&1 < /dev/null || true
rm -f "$app"
# If datacrumbs_run ended without stopping its server (it did so under `set -e` when the app exited non-zero,
# fixed in the izzet/datacrumbs fork, or when `timeout` killed it), the trace is still empty and the server keeps
# running into the next run. Stop it here and wait for the trace to be written.
if pgrep -f "$PREFIX/sbin/datacrumbs run" >/dev/null; then
  echo "WARN: tracer server still running after the app; stopping it" | tee -a "$LOG"
  sudo "$PREFIX/sbin/datacrumbs_server_stop.sh" >> "$LOG" 2>&1 || true
fi
t=$(find "$TRACEROOT" -name '*.pfw.gz' -newer "$mark" 2>/dev/null | head -1); rm -f "$mark"
[ -n "$t" ] || { echo "NO TRACE (see $LOG)"; exit 1; }
for i in $(seq 1 60); do [ -s "$t" ] && break; sleep 1; done
[ -s "$t" ] || { echo "EMPTY TRACE $t (see $LOG)"; exit 1; }
cp "$t" "$OUT"; echo "log $LOG"; echo "trace $OUT"
