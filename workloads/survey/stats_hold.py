#!/usr/bin/env python3
"""stats_hold.py SCRIPT [ARGS...] — run a workload script in this process, print STATS_READY with the pid,
then stay alive for a few seconds so `gds_stats -p PID -l 3` can read the cuFile per-process statistics
(the method NVIDIA's GDS Python blog shows). Run with CUFILE_STATS_LEVEL=3."""
import os, runpy, sys, time
sys.argv = sys.argv[1:]
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
except SystemExit:
    pass
print("STATS_READY", os.getpid(), flush=True)
time.sleep(float(os.environ.get("HOLD_S", "6")))
