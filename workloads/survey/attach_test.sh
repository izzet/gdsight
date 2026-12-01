#!/usr/bin/env bash
# attach_test.sh — E34: can a tool observe a GDS process that is already running? Starts svc_reader.py (KvikIO loop,
# 75 s), then while it runs: (1) Nsight Systems system-wide for 10 s (CUDA trace scope system-wide, NVTX, GDS, OS runtime,
# eBPF syscalls for the PID namespace, ftrace block_rq_issue), (2) GDSight's tracer server for 10 s. Reports what each
# recorded for the service's pid. Usage: bash attach_test.sh OUTDIR
set -u
D=$1; mkdir -p "$D"; D=$(cd "$D" && pwd); B=$HOME/repro/survey/bin
N=/opt/nvidia/nsight-systems/2026.5.2/bin/nsys; PREFIX=$HOME/dc-prefix-wheeldmaiter
T=/sys/kernel/debug/tracing; TRACEROOT=/mnt/nvme1/gdstrace-smoke/dc-traces
"$HOME/survey-venv/bin/python" "$B/svc_reader.py" --seconds 75 > "$D/svc.out" 2>&1 & sp=$!
until grep -q SVC_PID "$D/svc.out" 2>/dev/null; do sleep 0.5; done
PID=$(awk '/SVC_PID/{print $2}' "$D/svc.out"); echo "service pid $PID (started before both tools)" | tee "$D/attach.log"
sleep 5
# (1) Nsight Systems, system-wide, 10 s
echo 0 | sudo tee $T/tracing_on >/dev/null
sudo "$N" profile -o "$D/nsys_attach" --force-overwrite=true --cuda-trace-scope=system-wide -t cuda,nvtx,gds,osrt \
  --sample=system-wide --cpuctxsw=system-wide --syscall=pid-namespace --ftrace=block/block_rq_issue sleep 10 > "$D/nsys.out" 2>&1
echo 1 | sudo tee $T/tracing_on >/dev/null
sudo "$N" export --type sqlite --force-overwrite true -o "$D/nsys_attach.sqlite" "$D/nsys_attach.nsys-rep" >/dev/null 2>&1
sudo chown -R "$(id -un):$(id -gn)" "$D"
# (2) GDSight tracer server, 10 s (the same preparation tools/trace_cmd.sh does). In its own session: the server's stop
# script kills every process that carries the server's run id in its environment, which would include this script.
mark=$(mktemp); sleep 1
setsid bash -c '
  export SLURM_JOB_ID= LD_LIBRARY_PATH=
  sudo mkdir -p /var/run/datacrumbs && sudo chown "$(id -un):$(id -gn)" /var/run/datacrumbs
  pgrep -x datacrumbs >/dev/null || rm -f /var/run/datacrumbs/datacrumbs.runid
  export PATH='"$PREFIX"'/sbin:'"$PREFIX"'/bin:$PATH; source '"$PREFIX"'/bin/datacrumbs_setup >/dev/null 2>&1
  sudo setcap cap_sys_admin,cap_bpf,cap_perfmon,cap_dac_read_search+ep '"$PREFIX"'/sbin/datacrumbs 2>/dev/null
  sudo '"$PREFIX"'/sbin/datacrumbs_server_run.sh; echo "server started $(date +%T.%N)"; sleep 10
  echo "stopping $(date +%T.%N)"; sudo '"$PREFIX"'/sbin/datacrumbs_server_stop.sh' > "$D/gdsight_server.log" 2>&1 < /dev/null
t=""; for i in $(seq 1 60); do t=$(find "$TRACEROOT" -name '*.pfw.gz' -newer "$mark" 2>/dev/null | head -1); [ -n "$t" ] && [ -s "$t" ] && break; sleep 1; done
rm -f "$mark"; [ -n "$t" ] && cp "$t" "$D/gdsight_attach.pfw.gz"
wait $sp; cat "$D/svc.out" >> "$D/attach.log"
python3 - "$D" "$PID" <<'PY' | tee -a "$D/attach.log"
import collections, gzip, json, os, sqlite3, sys
D, pid = sys.argv[1], int(sys.argv[2])
q = sqlite3.connect(os.path.join(D, "nsys_attach.sqlite")); S = dict(q.execute("select id,value from StringIds"))
def tabs(): return {r[0] for r in q.execute("select name from sqlite_master where type='table'")}
T = tabs()
mine = lambda g: g is not None and (g >> 24) & 0xFFFFFF == pid
nv = [(t or S.get(i)) for t, i, g in q.execute("select text,textId,globalTid from NVTX_EVENTS")] if "NVTX_EVENTS" in T else []
nv_mine = [(t or S.get(i)) for t, i, g in q.execute("select text,textId,globalTid from NVTX_EVENTS") if mine(g)] if "NVTX_EVENTS" in T else []
sc = collections.Counter(S.get(n) for n, g in q.execute("select nameId,globalTid from SYSCALL") if mine(g)) if "SYSCALL" in T else {}
cu = sum(1 for (g,) in q.execute("select globalTid from CUPTI_ACTIVITY_KIND_RUNTIME") if mine(g)) if "CUPTI_ACTIVITY_KIND_RUNTIME" in T else 0
smp = sum(1 for (g,) in q.execute("select globalTid from COMPOSITE_EVENTS") if mine(g)) if "COMPOSITE_EVENTS" in T else 0
print("NSIGHT (system-wide, started after the service):")
print("  NVTX ranges of the service:", len(nv_mine), collections.Counter(nv_mine).most_common(4), "| all processes:", len(nv))
print("  CUDA API calls of the service:", cu, "| CPU samples of the service:", smp)
print("  eBPF syscalls of the service:", sum(sc.values()), dict(collections.Counter(sc).most_common(5)) if sc else {})
print("  diag:", [t[:110] for (t,) in q.execute("select text from DIAGNOSTIC_EVENT") if t and any(w in t.lower() for w in ("cuda","nvtx","gds","no ","not "))][:6])
p = os.path.join(D, "gdsight_attach.pfw.gz"); c = collections.Counter(); tids = set()
if os.path.exists(p):
    for ln in gzip.open(p, "rt", errors="replace"):
        ln = ln.strip().rstrip(",")
        if ln[:1] != "{": continue
        try: e = json.loads(ln)
        except ValueError: continue
        if e.get("tid") == pid:   # DataCrumbs' chrome writer: tid field = process id (pid/tid swapped)
            c[e.get("name")] += 1
print("GDSIGHT (tracer started after the service):", "trace", "found" if os.path.exists(p) else "MISSING")
print("  events of the service:", sum(c.values()), c.most_common(8))
PY
