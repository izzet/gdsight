# `gdsight-trace`: run an app under the GDSight tracer

Status: built and tested on a Chameleon RTX 6000 node on 2026-12-21 (results below). Step 7 of
[datacrumbs-plugins.md](datacrumbs-plugins.md). The script is `tracer/bin/gdsight-trace.in`; the
`tracer/` build installs it as `<prefix>/bin/gdsight-trace`.

## Why

The old fork shipped `datacrumbs_run --app "CMD"`, which started the tracer, ran the app and
stopped the tracer, and `datacrumbs_setup`; 22 drivers in `tools/` call them. datacrumbs-utils
at the top of the plugin stack still installs commands with those names, but they are different
tools: `datacrumbs_run --node-list N --probe-file P` starts the `datacrumbs@<run-id>` systemd
service on a list of nodes and `datacrumbs_stop` stops it. Neither runs an app. Under a scheduler
(Flux or SLURM), the job prolog and epilog start and stop that service.

`gdsight-trace` does the single-machine cycle for one app run. It needs no service and no
scheduler, and it runs only DataCrumbs' own commands; nothing in GDSight depends on it.

## Without gdsight-trace

GDSight is a DataCrumbs plugin, so a build of `tracer/` runs the way DataCrumbs documents
(docs/run.rst, docs/deployment.rst), with GDSight's host config:

```
P=<prefix>
sudo $P/sbin/datacrumbs_probe_manager &                       # or its systemd unit
$P/bin/datacrumbs_probe_configurator $P/share/gdsight/probes/gdsight.yaml probes.json.gz
sudo $P/sbin/datacrumbs probes.json.gz <run-id> $USER &       # trace path and ready file in its log
datacrumbs_wrap ./app ...                                     # or ./app: the build traces every process
sudo kill -INT <tracer pid>                                   # writes the trace
```

Checked on the RTX 6000 node on 2026-12-21, with `gds_probe_check` and `check_trace.py` as in
`node_check.sh`: PASS, 33/33 records, both with and without `datacrumbs_wrap`. DataCrumbs' docs give
the tracer command without `<user>`; the binary requires it (since datacrumbs `0a49ef6`, upstream
`develop` too) and otherwise prints its usage and exits. Not checked yet: the systemd path
(`datacrumbs@<run-id>.service`) and Flux or SLURM.

## Usage

```
gdsight-trace [-c CONFIG] [-p FRAGMENT]... [-o TRACE.pfw.gz] -- APP [ARGS...]
```

| option | meaning |
|---|---|
| `-c CONFIG` | host config: a name from `<prefix>/share/gdsight/probes` or a path; default `gdsight`, every layer for nvidia-fs and P2PDMA |
| `-p FRAGMENT` | a probe fragment appended to it: a name from the same folder (`cudamem`) or a path; repeatable |
| `-o TRACE` | where the trace goes; default `./gdsight-<date>-<time>.pfw.gz`. The tracer's log goes beside it, ending in `.log` instead of `.pfw.gz` |

- The app runs as the calling user, with the caller's environment, in the foreground. Its output
  is untouched; the wrapper's own messages go to stderr, prefixed `gdsight-trace:`.
- To bound the app's run time, put `timeout` inside: `gdsight-trace -- timeout 300 APP`.
- Exit status: the app's. 125 when tracing failed: the tracer did not start (the app did not run)
  or wrote no trace. 130 when interrupted before the app ran.
- Needs passwordless sudo for the probe manager and the tracer, as `datacrumbs_run` did.
- Environment: `GDSIGHT_CACHE_DIR` (signed probe files, default `~/.cache/gdsight`),
  `GDSIGHT_READY_TIMEOUT` (seconds, default 300), `GDSIGHT_DRAIN` (seconds between the app's exit
  and stopping the tracer, default 1).

```
gdsight-trace -o run1.pfw.gz -- gdsio -f /mnt/nvme1/f -d 0 -w 1 -s 1G -i 1M -x 0 -I 1
```

```
gdsight-trace: tracer ready in 0.5s: requested=70 attached=64 failed=6
gdsight-trace: not attached (absent on this machine): nvme.nvme_setup_cmd ...
gdsight-trace: run gdsight2026122023551022348: gdsio ...
gdsight-trace: trace: ~/run1.pfw.gz (2.0M, 222257 events, 0 failed); app exit status 0
```

## What it does

The steps are the commands above, one run at a time:

1. Refuses to start if a DataCrumbs tracer is already running on the machine, and prints how to
   stop it. Only one can trace at a time.
2. Composes the host config from `CONFIG` and the fragments, and signs it with
   `datacrumbs_probe_configurator`. Signing needs the probe manager (root, local mode, Unix
   socket): the wrapper starts it, after removing a socket a dead manager left behind, signs, and
   stops it. A manager already running is used and left running. The signed file is cached in
   `<cache>/<key>/probes.json.gz` with the composed `host.yaml` and `sign.log`; the key hashes the
   prefix, the composed config and the tracer binary. It is reused for 6 days; signatures expire
   after 7 (`DATACRUMBS_PROBE_SIGNATURE_TTL_SECONDS`).
3. Starts the tracer, `sudo <prefix>/sbin/datacrumbs <signed file> <run id> <user>`, with a new
   run id for every run, and waits for the ready file the tracer names in its log. If the tracer
   exits first, prints the end of its log and exits 125.
4. Runs the app.
5. Waits `GDSIGHT_DRAIN` seconds, sends SIGINT to the tracer it started and waits up to 120 s for
   it to exit. Moves the trace the tracer named in its log to `-o`.
6. Reports on stderr: the probes that did not attach, the trace path, its size and event counts.

In the script each step is a function, and `main` calls them in order: `parse_args`,
`check_can_trace`, `sign_probe_file` (`compose_host_config`, `start_probe_manager`, `sign`,
`stop_probe_manager`), `start_tracer`, `run_app`, `stop_tracer`, `save_trace`. Each function that
runs a DataCrumbs command shows it in its first comment line.

Root processes (the tracer, the probe manager) start with `sudo -b` in their own session, so a
Ctrl-C at the terminal reaches only the wrapper and the app. Each writes its pid as the first line
of its log. The wrapper reads that line and `/proc/<pid>/comm` with bash's own `read` and counts
its waits in bash, never in a `$(...)` subshell or `$(seq ...)`, which a Ctrl-C would kill: an
empty answer would make a running tracer look gone. The tracer stops on SIGINT and writes its
trace then; the probe manager handles no signals and gets SIGTERM.

Ctrl-C:

- while the app runs: it reaches the app; the wrapper then stops the tracer, keeps the trace and
  returns the app's status (130 for an app that Ctrl-C ended);
- before the app runs (signing, tracer start): the wrapper stops what it started, drops the trace
  of the tracer's start (the log stays) and exits 130. The trap is set on the script's first line:
  bash drops a Ctrl-C that arrives while a child it waits for exits normally, as `sudo` does.

## Decisions

- A bash script, installed by `tracer/` into `<prefix>/bin`. A Python command can replace it when
  GDSight becomes a package; the steps stay the same.
- One tracer start and stop per app run, as `datacrumbs_run` did. That costs about 4 s per run
  (below); a `gdsight-trace start` / `stop` pair can bracket many runs later if a driver needs it.
- Scope unchanged: `tracer/` builds with `DATACRUMBS_TRACE_ALL_PROCESSES_OPT=ON`, so every process
  on the machine is traced, and the analysis keeps the workload's process, as the scripts in
  `tools/` already do. Tracing only the app is a separate decision: DataCrumbs would have to key
  its `pid_map` by process.

## Tested on the RTX 6000 node (2026-12-21)

Build: datacrumbs `9b01828`, datacrumbs-utils `045c53e`; driver 560.35.05, CUDA 12.6, kernel
6.8.0-151. The node has no NVMe and no nvidia-fs, so those probes do not attach and GDS runs in
compatibility mode.

- `node_check.sh` now runs `gds_probe_check` through `gdsight-trace` (run8, run9, and run10 with
  the script split into one function per step): PASS, 0 problems in 33 expected records, 0 failed
  events, pid written as the process.
- `wrapper-tests.sh`, 64 checks, all pass with the split script:
  - the first run signs, from a bare environment (`env -i`, no bpftools on `PATH`); the second
    reuses the signature; the P2PDMA config signs separately;
  - `gdsio` with 4 writer threads: 256 `cuFileWrite` events, one process, 5 threads;
  - an app that exits 3: status 3, trace kept;
  - Ctrl-C while the app runs: 130, trace kept;
  - Ctrl-C during tracer start at 11 moments (0.05 s to 1.2 s) and from an empty cache at 11
    moments (0.1 s to 2.5 s: before signing, while signing, while the tracer starts, once it is
    ready): 130 each time, no tracer or manager left running, no trace left behind;
  - a second `gdsight-trace` while one runs: refused with 125, the first unaffected;
  - an unknown config or fragment, `-o` without a value, no app: 125 each.
- Times: tracer ready 0.5–0.6 s after start; stopping takes about 2.9 s (the tracer detaching its
  probes and writing the trace; its event loop polls every 10 ms). A traced `true` takes 4.6 s,
  with the 1 s drain; with signing, 5.7 s.

Found and fixed while testing:

- The probe manager installs no signal handlers. Started from a shell that ignores SIGINT (any
  background job), it ignored SIGINT and each signing waited 30 s before killing it; it now gets
  SIGTERM.
- A Ctrl-C during tracer start killed the `$(...)` subshell that was reading the tracer's pid, and
  the tracer was left running. The pid is now read in the wrapper's own shell, and the cleanup reads
  it from the log if it had not been read yet.
- A Ctrl-C during the first `sudo` check was dropped (above); the trap now comes first.
- An interrupted start left the tracer's trace in its trace directory; it is now dropped.
- After the split into functions, a Ctrl-C at 1.5 s from an empty cache landed while the wrapper
  checked whether the tracer was still starting. It killed the `$(cat /proc/<pid>/comm)` subshell,
  the tracer looked gone, and it was left running (42 of 48 checks passed; the rest failed
  because of it). The same race was in the version that passed 48/48. `$(seq ...)` loops had the
  same flaw; in the stop loop, one could have ended the wait early and sent SIGKILL, losing the
  trace. Both now use bash builtins (300,000 reads of `/proc/<pid>/comm` under 3,473 Ctrl-Cs
  returned no wrong answer), and a tracer that exits before it is ready still goes through the
  cleanup.

## After this

- The 22 drivers: drop `source $PREFIX/bin/datacrumbs_setup`, and replace
  `datacrumbs_run --app "CMD"` plus the newest-file lookup (`ls -t $TRACEDIR/*/*/*/*.pfw.gz | head -1`)
  with `gdsight-trace -o FILE -- CMD`. The ones that preload the old client library
  (`libdatacrumbs_client.so`) drop it; with every process traced, no client is needed.
- The analysis scripts read the new event names (the rename table in datacrumbs-plugins.md).
- `chameleon/build_datacrumbs.sh` builds `tracer/`; the README points at `tracer/` and
  `gdsight-trace`.
- Not in it yet: saving the data files' extent maps with the trace, which the step 7 plan listed.
  The address-basis scripts still run `filefrag` on the data file when they analyse a trace.
- NVMe, nvidia-fs and P2PDMA were checked in a virtual machine (datacrumbs-plugins.md), not yet on a
  GDS node; the RTX node has no NVMe.
