# AGENTS.md

Guidance for coding agents working in this repository. People should start with
[README.md](README.md); this file adds what an agent needs to work here safely: the state of the
code, how to build and check it, and what is left to do. Keep it current when any of that changes.

## What GDSight is

GDSight traces GPUDirect Storage (GDS) I/O per operation across layers: the cuFile call in user
space, the GDS transport in the kernel (nvidia-fs, or PCI P2PDMA), and the NVMe commands at the
device. It ties each NVMe command back to the read or write that caused it, by address (the
operation's byte range mapped through the file's extents to device sectors) and by time (a
`corr_id` minted at the cuFile call and carried into the kernel probes).

It has two halves:

- **Tracer:** eBPF probes that run as plugins of [DataCrumbs](https://github.com/llnl-asr/datacrumbs).
  They write [DFTracer](https://github.com/llnl-asr/dftracer)-format traces (`.pfw.gz`).
- **Analysis:** `analyzer/` (`gdsight-analyze`) reports on one trace from the new build. The paper's
  scripts in `tools/` attribute device commands in traces from the released build. The address-based
  ones also read the data file's extent map, by running `filefrag -v` on the file, so they must run
  on the traced machine while the file is unchanged. Those that use only `corr_id` run anywhere.

The method and results are in the PDSW'26 paper (see README.md).

## State of the code (December 2026)

Two tracer builds exist side by side. Know which one you are touching.

| | released (v1.1.0, the paper) | new (`tracer/`, not released yet) |
|---|---|---|
| where the probes live | inside a DataCrumbs fork, the `external/datacrumbs` submodule (`4b24f79`) | `tracer/plugin/`, built into DataCrumbs as an external plugin |
| DataCrumbs | the old fork | upstream DataCrumbs plus a stack of plugin-support branches in `izzet/datacrumbs` (`bee7515`) and `izzet/datacrumbs-utils` (`045c53e`), pinned in `tracer/CMakeLists.txt` |
| build | `chameleon/build_datacrumbs.sh` | `cmake -S tracer ...` (below) |
| run | the old fork's `datacrumbs_run --app "CMD"`, used by the drivers in `tools/*.sh` | `<prefix>/bin/gdsight-trace`, or DataCrumbs' own commands |
| `pid` / `tid` in traces | swapped: `pid` holds the thread id, `tid` the process id | correct: `pid` is the process, `tid` the thread |
| verified | the paper's experiments | on a GPU node without NVMe: the cuFile and CUDA-copy probes; in VMs with an emulated NVMe drive (kernels 5.19 to 7.0, NVIDIA's nvidia-fs module): the NVMe, P2PDMA and nvidia-fs probes; not yet on a GDS node |

Every trace made before the new build has `pid` and `tid` swapped, including all traces behind the
paper. The analysis scripts keep the busiest `pid`, which in those traces is one thread, so they
undercount multi-threaded workloads. Swap the two fields when reusing an old trace; there is no
conversion tool.

The new build names some events differently (an event is named after the function it attaches
to). `tracer/test/check_trace.py` has the rename table (`OLD_TO_NEW`) and
`docs/design/datacrumbs-plugins.md` ("Event names") explains it:

| old trace | new build |
|---|---|
| category `custom1` | `sys_io` |
| `nvfs_io` | `nvfs_io_start_op` |
| `batchentry`, `batchdone` | `cuFileBatchIOSubmit`, `cuFileBatchIOGetStatus` |
| `libc_fread`, `libc_preadv`, ... | `fread`, `preadv`, ... |
| `cufile` / `cudaMemcpy*`, `cuMemcpy*`, direction in `offset` | category `cudamem`, same names, arg `kind` |
| category `block` | `nvme`, same names |

The analysis scripts in `tools/` still expect the old names, and the drivers still call the old
`datacrumbs_run`, so `tools/` works only with the released build for now (see Open work).

Design notes for the new build: `docs/design/datacrumbs-plugins.md` (the plugin design and the
branch stack), `docs/design/gdsight-trace.md` (the run command, and how it was tested) and
`docs/design/analyzer.md` (the analyzer).

## Repository map

| path | what |
|---|---|
| `tracer/` | the new tracer: a CMake superbuild of DataCrumbs with GDSight's plugins |
| `tracer/plugin/` | the probes: `cufile` (uprobes on libcufile, mints `corr_id`), `cudamem` (CUDA memory copies), `nvme` (NVMe driver), `transport` (which GDS transport moved the data: nvidia-fs, P2PDMA); `plugin.cmake` declares them with `datacrumbs_add_plugin` |
| `tracer/probes/` | probe lists (YAML), one per layer, composed at build time into the host config `gdsight`; `cudamem.yaml` is an optional fragment. File name, trace category and `-p` name are the same word: the naming rules are in `docs/design/datacrumbs-plugins.md` |
| `tracer/bin/gdsight-trace.in` | the run command (bash), installed as `<prefix>/bin/gdsight-trace` |
| `tracer/test/` | the hardware test: `gds_probe_check.c` calls every probed function with known arguments, `check_trace.py` checks the trace against what it did, `node_check.sh` runs both |
| `analyzer/` | `gdsight-analyze`, the report of one trace (Python, on dftracer-utils); [analyzer/README.md](analyzer/README.md) |
| `tools/` | analysis (Python), experiment drivers (bash), figures; [tools/README.md](tools/README.md) |
| `workloads/` | GDS workloads: cuFile C programs and library readers; [workloads/README.md](workloads/README.md) |
| `chameleon/` | bring-up scripts for a Chameleon GPU node, and the released tracer's build |
| `results/` | one note per experiment with its data, figures, overhead, P2PDMA runs |
| `external/` | submodules: the old DataCrumbs fork, DFTracer, DFAnalyzer, NIXL |
| `docs/design/` | design notes |
| `website/` | the project website |

## Installing and running the new build

README.md, "Trace your own application", is the guide for people. This is the same procedure with a
check after each step. Stop at a failed check and report it.

1. **Prerequisites.** Linux x86_64; kernel 5.17 or later with BTF; CUDA with `libcufile`; `sudo`
   without a password. Do not install packages or change `sudoers` without the user's agreement.

   ```bash
   uname -r; ls /sys/kernel/btf/vmlinux; sudo -n true && echo "sudo ok"
   ls "${CUDA_HOME:-/usr/local/cuda}"/lib64/libcufile.so.0
   ```

   `tracer/test/node_check.sh` names the Ubuntu packages that are missing; the full list is in
   README.md.

2. **libbpf 1.5.0 and bpftool 7.5.0**, which Ubuntu does not package:

   ```bash
   export GDSIGHT=$HOME/gdsight-install
   git clone --recurse-submodules --branch v7.5.0 https://github.com/libbpf/bpftool.git build/bpftool
   make -C build/bpftool/libbpf/src -j"$(nproc)" PREFIX="$GDSIGHT" LIBDIR="$GDSIGHT/lib" install
   make -C build/bpftool/src -j"$(nproc)" prefix="$GDSIGHT" install-bin
   export PATH=$GDSIGHT/bin:$GDSIGHT/sbin:$PATH PKG_CONFIG_PATH=$GDSIGHT/lib/pkgconfig
   pkg-config --modversion libbpf && bpftool version       # 1.5.0, v7.5.0
   ```

3. **Tracer.** It fetches DataCrumbs and datacrumbs-utils at the commits pinned in
   `tracer/CMakeLists.txt`; `-DGDSIGHT_DATACRUMBS_SOURCE_DIR=<checkout>` builds a local DataCrumbs
   instead.

   ```bash
   cmake -S tracer -B build/tracer -G Ninja -DCMAKE_INSTALL_PREFIX="$GDSIGHT"
   cmake --build build/tracer
   gdsight-trace --help && ls "$GDSIGHT"/share/gdsight/probes      # gdsight.yaml and cudamem.yaml
   ```

4. **Analyzer** (Python 3.9 or later; no GPU, no root):

   ```bash
   python3 -m venv "$GDSIGHT/venv" && "$GDSIGHT/venv/bin/pip" install ./analyzer
   ln -s "$GDSIGHT/venv/bin/gdsight-analyze" "$GDSIGHT/bin/" && gdsight-analyze --help
   ```

5. **Check the machine** with a program whose I/O is known. `DATA` is a directory on the GDS mount:

   ```bash
   PREFIX=$GDSIGHT SKIP_BUILD=1 DATA=/mnt/nvme1 tracer/test/node_check.sh
   ```

   It must end with `PASS`. Then read the `not attached` line: a PASS does not cover the functions it
   names. Expected there: one of `pci_p2pdma_map_segment` (kernels before 6.16) and
   `__pci_p2pdma_update_state` (6.16 and later), or both when the kernel has no P2PDMA support; and the `nvidiafs` functions on a machine without
   nvidia-fs. On a GDS node, `nvme_setup_cmd` there is a failure, and so are the `nvidiafs`
   functions when the node uses nvidia-fs, or both `p2pdma` functions when it uses P2PDMA.

6. **Trace and report:**

   ```bash
   gdsight-trace -o run.pfw.gz -- ./app args
   gdsight-analyze --json report.json run.pfw.gz
   ```

`gdsight-trace` signs the probe list (cached for 6 days), starts the tracer as root, runs the app
as you, stops the tracer and moves the trace to `-o`. Its exit status is the app's, 125 when tracing
failed, 130 when interrupted before the app ran.

Reading a report:

- Look at `layers` first. A layer marked `-` was not recorded, so its zeros mean nothing.
- No cuFile calls usually means the application loaded another `libcufile`, such as a Python
  wheel's. README.md, "Python wheels", has the fix.
- The analyzer reports and does not diagnose. State its numbers and their `basis`, and count the
  "not attributed" commands; do not present a guess as its finding.
- It refuses traces from the released build.

`gdsight-trace` is a shortcut. The same run with DataCrumbs' own commands:

```bash
P=$GDSIGHT
sudo $P/sbin/datacrumbs_probe_manager &
$P/bin/datacrumbs_probe_configurator $P/share/gdsight/probes/gdsight.yaml probes.json.gz
sudo $P/sbin/datacrumbs probes.json.gz <run-id> $USER &   # its log names the trace file
./app args
sudo kill -INT <tracer pid>                               # the tracer writes the trace on SIGINT
```

DataCrumbs' docs show the tracer command without `<user>`; it is required.

Facts that matter when changing the run path:

- The build traces every process on the machine (`DATACRUMBS_TRACE_ALL_PROCESSES_OPT=ON`). The
  analysis keeps the workload's process.
- One tracer per machine at a time. It runs as root, so stop it through `sudo kill`.
- The tracer stops and writes its trace on SIGINT. The probe manager handles no signals; stop it
  with SIGTERM (a background shell starts it with SIGINT ignored).
- Signed probe files expire after 7 days.
- A Ctrl-C kills `$(...)` subshells in bash. In `gdsight-trace`, pids and process state are read
  with builtins for that reason; keep it that way.

## Checks

Run what CI runs (`.github/workflows/checks.yml`) before committing:

```bash
for f in $(git ls-files '*.sh'); do bash -n "$f"; done
git ls-files '*.sh' | xargs shellcheck --severity=error
python -m py_compile $(git ls-files 'tools/*.py' 'workloads/*.py' 'chameleon/*.py' 'tracer/*.py' 'analyzer/*.py')
bash -n tracer/bin/gdsight-trace.in && shellcheck --severity=error tracer/bin/gdsight-trace.in
python -m unittest discover -s analyzer/tests      # with the analyzer installed
```

CI does not build the tracer.

The tracer can only be tested on a GPU node with `sudo`:

```bash
DATA=/mnt/nvme1 tracer/test/node_check.sh                         # nvidia-fs or P2PDMA
python3 tracer/test/check_trace.py compare old.pfw.gz new.pfw.gz  # event counts per layer, old vs new
```

A pass prints `PASS: 0 problem(s) in N expected records`. On a node without NVMe or nvidia-fs, GDS
falls back to compatibility mode and those probes do not attach; the run still checks cuFile and
CUDA.

## Working on a GDS node

- Do not disable ACS; it destabilized P2P and dropped the NVMe controller. `amd_iommu=off` is
  enough.
- GDS reads are safe; GDS writes are riskier. Create test files with `dd`.
- Under `set -o pipefail`, do not pipe `gdscheck` into `grep -q`.
- [chameleon/README.md](chameleon/README.md) has the rest of the bring-up notes.

## Conventions

- Do not commit traces or large data; `.gitignore` covers most. `results/` holds notes, small data
  and figures.
- No hard-coded user paths, hostnames or CUDA install paths. Scripts resolve paths from the
  repository root (`REPO` overrides it).
- Changes to DataCrumbs itself belong in the plugin stack in `izzet/datacrumbs` (one branch per
  change, stacked; see `docs/design/datacrumbs-plugins.md`), not in `tracer/`. Proposing them
  upstream to `llnl-asr` is the maintainers' call.

## Open work

In order. The analyzer's design, and why the tracer items come first, are in
`docs/design/analyzer.md`.

1. Close three tracer gaps: traces from the new build had no file paths (DataCrumbs dropped its
   `SH` records), cuFile calls did not record their file, and NVMe commands do not record their
   drive. The first two are fixed and checked on a GPU node (DataCrumbs `fix/file-metadata`,
   pinned; the `fh`, `dev` and `ino` args in `tracer/plugin/cufile.bpf.c`); the drive needs a
   node with NVMe.
2. `analyzer/`, the `gdsight-analyze` command: a per-operation report of one trace from the new
   build (operations, routes, device commands, amplification, attribution basis), on
   dftracer-utils. It reports; diagnosis is out of scope. The first version is built and tested
   (the `corr_id`, thread and sole bases, routes, files, JSON), and CI runs its tests.
3. Make `gdsight-trace -x FILE` save each data file's extent map with the trace, and add the
   address basis to the analyzer.
4. Switch the experiment drivers in `tools/*.sh` from the old `datacrumbs_run --app` to
   `gdsight-trace`, and the scripts in `tools/` to the new event names.
5. Make the node build script (`chameleon/`) build `tracer/`. When item 6 is done, drop the
   "preview" note in README.md and this file's "verified" row.
6. Validate the new build end to end on a node with NVMe and nvidia-fs, then with P2PDMA: run
   `node_check.sh` on each transport, compare old and new builds on the same program, rerun
   selected paper experiments, and measure overhead.
7. Release: the analyzer as a Python package, a small sample trace, and the plugin-support
   branches and DataCrumbs fixes proposed upstream (open as drafts: llnl-asr/datacrumbs
   #190–#198, llnl-asr/datacrumbs-utils #3–#6). The tracer and the analyzer are in review as
   gdsight #20 and #21.
