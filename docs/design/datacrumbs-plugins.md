# GDSight as a DataCrumbs plugin

Status: agreed design, 2026-12-19. DataCrumbs work is done as a stack of branches in
`izzet/datacrumbs` (and `izzet/datacrumbs-utils` where needed). GDSight builds against the top
branch of that stack, so it does not wait for upstream (`llnl-asr/datacrumbs`) to merge.

Steps 1–5e are done: the top is datacrumbs `fix/file-metadata` `bee7515` with
datacrumbs-utils `fix/auto-realpath` `045c53e`. GDSight's step 6 is in `tracer/`, pinned to
that pair, and was checked on a GPU node on 2026-12-20 (see "Checked on a GPU node"). Step 7's
run command, `gdsight-trace`, is built and was tested there on 2026-12-21
([gdsight-trace.md](gdsight-trace.md)).

## Goal

- GDSight's probes live in the gdsight repository, not in a DataCrumbs fork.
- GDSight pins an upstream DataCrumbs commit (and a `datacrumbs-utils` commit) and adds its probes
  to that build from outside the DataCrumbs tree.
- One DataCrumbs build serves both GDS transports (nvidia-fs and PCI P2PDMA) and any CUDA
  install: nothing about the target machine is fixed at compile time.
- DataCrumbs' trust model stays as it is: users choose, through a signed probe file, among
  programs that whoever built DataCrumbs compiled in. No user-supplied BPF is loaded at run time.

## How a generic probe works today

```
YAML ──configurator──▶ signed probe file ──runtime──▶ for each target function:
  (what to trace)       (function, library)          assign event_id and cookie
                                                     event_arg_config_map[cookie] = event_id
                                                     attach the shared program with the cookie
BPF program: bpf_get_attach_cookie → event_id → event ──server──▶ name = category_map[event_id]
                                                                 decode by event->type → trace
```

The runtime decides where programs attach and what each event is called; the BPF code only reads
its cookie (`src/datacrumbs/server/bpf/generic.bpf.c`, `server/process/server.impl.cpp`).

## Where custom probes break today (upstream `develop`, 735b549)

1. **Compile.** `shared.h` includes `custom_probes_process.h`, so each plugin's userspace decode
   header (C++, `<bpf/bpf.h>`) enters the BPF compile and collides with `vmlinux.h`. Enabling
   upstream's own `sys_io` example fails with 21 errors; GDSight's plugins fail the same way.
   With the decode headers left out, GDSight's four BPF plugins compile and link unchanged and
   all their programs appear in the skeleton (checked on an Ubuntu 22.04 build host).
2. **Attach.** Custom programs attach only through skeleton auto-attach, to targets written in
   their `SEC()` names at compile time (for GDSight, `/usr/local/cuda-12.6/.../libcufile.so` and
   Ubuntu's libc path). `is_supported_runtime_probe_type()` excludes `CUSTOM`, so the runtime
   ignores custom entries in the probe file.
3. **Naming.** The same check keeps custom probes out of `category_map`, so their events would
   be logged as "No category found for event_id".

Custom probes are only reachable by editing `etc/datacrumbs/plugins/custom_probes/custom_probes.h.in`
inside the DataCrumbs tree, where every include is commented out.

## Design

### 1. A plugin is a folder with a `plugin.cmake`

```
tracer/
  CMakeLists.txt         builds DataCrumbs and datacrumbs-utils at pinned commits with plugin/
  plugin/
    plugin.cmake         four datacrumbs_add_plugin() calls, one per event layout
    gdsight_corr.bpf.h   corr_id maps, shared by cufile, nvme and transport (gdsight_cufile defines them)
    cufile.bpf.{h,c},  cufile_decode.cpp    gdsight_cufile: cuFile calls (uprobes)
    cudamem.bpf.{h,c}, cudamem_decode.cpp   gdsight_cudamem: CUDA memory copies (uprobes)
    nvme.bpf.{h,c},    nvme_decode.cpp      gdsight_nvme: NVMe command issue and completion
    transport.bpf.{h,c}, transport_decode.cpp   gdsight_transport: which GDS transport moved the data (nvidia-fs, P2PDMA)
  probes/                capture_probes entries, one per layer
    cufile.yaml, nvme.yaml, nvidiafs.yaml, p2pdma.yaml, cudamem.yaml (optional)
```

The build composes one host config, `gdsight.yaml`, from these (all but `cudamem.yaml`) plus
DataCrumbs' `sys_io` entry, into `<prefix>/share/gdsight/probes`. It covers both GDS transports:
functions the machine does not have are reported as not attached, and the rest runs.

Naming rules, for the probes here and new ones:

| what | rule | example |
|---|---|---|
| probe file | `<layer>.yaml`: the library or driver whose functions it attaches to, lowercase, one word | `nvme.yaml` |
| `name:` in it, the event category in traces | the same word | `nvme` |
| `gdsight-trace -p` | the same word | `-p cudamem` |
| plugin | `gdsight_<layer>`, with sources `<layer>.bpf.{h,c}` and `<layer>_decode.cpp` | `gdsight_nvme` |
| event | the function it attaches to, unchanged | `nvme_setup_cmd` |

- A layer gets its own plugin when its records have their own fields. Layers with the same record
  share one, named after what they have in common: `nvidiafs` and `p2pdma` are the two GDS
  transports, and their record is only "this function ran, for this `corr_id`", so both use
  `gdsight_transport` (as does the test's `corrtest`).
- An argument is named for what it holds. A CUDA copy's direction is `kind`, not `offset`.
- One layer is one file. Functions that differ between kernel or library versions are listed
  together, and those missing on a machine do not attach. `p2pdma.yaml` lists
  `pci_p2pdma_map_segment` (kernels before 6.16) and `__pci_p2pdma_update_state` (6.16 and later).
  A kernel built with `CONFIG_PCI_P2PDMA` has exactly one of them (checked: 6.2 to 7.0); one built
  without it, like Ubuntu's 5.19, has neither.

A plugin has one event type and one decoder, so GDSight is four plugins, one per event layout.
nvidia-fs and P2PDMA records had the same layout, so one kprobe program (`gds_transport`) serves
both; the probe entry's name sets the category. Programs that share a signature are shared across
functions (one exit program for every cuFile call), since the cookie carries the event id: 21
programs replace the old fork's 57 (not counting `sys_io`).

Decided: plugins are declared in CMake, not in a YAML manifest. This follows DataCrumbs' existing
split: YAML selects probes at run time (`capture_probes`), CMake wires code in at build time.
Upstream has no earlier plugin-manifest design in either form.

### 2. Build: plugins from outside the tree

- `-DDATACRUMBS_PLUGIN_DIRS=<dir>[;<dir>...]` includes each folder's `plugin.cmake`.
- `datacrumbs_add_plugin(NAME <name> BPF <sources> DECODER <sources>)` compiles the BPF sources as
  their own object, which joins the objects already linked with `bpftool gen object`, and adds
  the decoder sources to the server target only. Decoders never reach the BPF compile.
- Upstream's `sys_io` becomes an in-tree plugin through the same function, and CI builds it.

### 3. Event types by plugin name

- Plugin authors refer to their event type by name. The build assigns each plugin a number and
  generates a header with `DATACRUMBS_PLUGIN_TYPE_<NAME>`, which the BPF code writes into
  `event->type`; the build rejects duplicate names.
- Decoders register under the plugin name, `DATACRUMBS_REGISTER_DECODER(<name>, fn)`, replacing
  the `GET_DATA_2_EXISTS` ... `GET_DATA_10_EXISTS` slots in `event_processor.cpp`.
- Plugin event structs begin with the same header fields as generic events (type, id, event_id,
  ts, dur), as GDSight's already do.

### 4. Attach and naming at run time

- Custom programs use bare `SEC("uprobe")`, `SEC("uretprobe")`, `SEC("kprobe")` with autoattach
  off, and read their event_id from the attach cookie as generic programs do (instead of fixed
  ranges such as `BLOCK_EVENT_ID_START 300000`).
- A probe-set entry names the program and its target:
  ```yaml
  - name: cufile
    probe: custom
    type: custom
    plugin: gdsight_cufile
    targets:
      - {program: gds_cufile_rw_entry, function: cuFileRead, binary: "auto:libcufile.so.0"}
      - {program: gds_cufile_exit, function: cuFileRead, binary: "auto:libcufile.so.0", ret: true}
  ```
- The configurator (`datacrumbs-utils`) resolves `auto:<soname>` through `ldconfig`, `CUDA_HOME`
  and the usual CUDA locations, and writes the absolute path into the signed file. Decided: the
  resolution lives in the configurator, so every uprobe benefits.
- The runtime handles custom entries like generic ones: assign event_id and cookie, add
  `category_map[event_id] = (probe, function)`, find the program by name in the loaded object,
  attach it (kprobe by symbol, including module symbols such as nvidia-fs; uprobe on the
  resolved library) with the cookie.
- The signing service checks that each named program exists in an installed plugin.
- Which probe set is signed decides what attaches, so one build covers both transports. A missing
  target (nvidia-fs on a P2PDMA node) is recorded in the runtime probe-status database and the run
  continues.
- Attach cookies on kprobes and uprobes need Linux 5.15 or later, as the generic probes already do.

### 5. Single-machine mode

- Today a single machine needs munge running, the root signing service, and re-signing every
  7 days (`DATACRUMBS_PROBE_SIGNATURE_TTL_SECONDS`).
- Local mode: the signing service listens on a Unix socket and authenticates callers with
  `SO_PEERCRED`; munge becomes optional at build time. The cluster path stays as it is.

### 6. Event names

Decided (step 6): GDSight follows DataCrumbs' naming. An event is named after the function it
attaches to, and its category is the probe entry's name. DataCrumbs gets no event-name feature.
Older traces (the paper's, the e37–e39 survey) use some other names, so the analysis applies one
rename table when it loads a trace:

| old trace | plugin build |
|---|---|
| category `custom1` | `sys_io` |
| `nvidiafs` / `nvfs_io` | `nvidiafs` / `nvfs_io_start_op` |
| `cufile` / `batchentry`, cookie in `count` | `cufile` / `cuFileBatchIOSubmit`, args `entry` and `cookie` |
| `cufile` / `batchdone`, cookie in `count`; none for a zero cookie | `cufile` / `cuFileBatchIOGetStatus`, arg `cookie`, also when it is 0 |
| `block` / `nvme_setup_cmd` | `nvme` / `nvme_setup_cmd` |
| `block` / `nvme_complete_rq` (both completion paths) | `nvme` / `nvme_complete_rq` or `nvme_complete_batch_req` |
| `cufile` / `cudaMemcpy*`, `cuMemcpy*`, direction in `offset` | `cudamem` / same names, arg `kind` |

A `cuFileBatchIOSubmit` record with an `entry` arg is one batch entry; without it, the call.

The probe set is the old fork's newest, `legacy/develop` (`d1da43f`), not main's `4b24f79`. Its
build variants become probe-file choices: the libcufile path (CUDA 12.6, 12.8, a wheel) is the
`binary` of each target, the CUDA copy probes are the optional `cudamem.yaml`, and the P2PDMA hook
of kernels 6.16 and later is a second function in `p2pdma.yaml`. The variants existed because libbpf fails the whole skeleton
when a fixed target is missing; run-time attach marks the function invalid and goes on.

The fork's `sys_io` changes (offset, buffer and requested bytes on data calls, `fread`/`fwrite`,
the fd-to-file map per process) go into DataCrumbs' own `sys_io` (step 5b), not into GDSight.

### Deferred

Decoding plugin events generically from their struct's BTF, so a plugin needs no C++. Not now.

## Branch stack

Each branch is based on the one before it and is useful on its own.

| # | branch | repo | content |
|---|---|---|---|
| 1 | `fix/build-portability` | datacrumbs | the four build bugs below |
| 2 | `feat/plugin-decoders` | datacrumbs | decoders in the server only, registry by plugin name, generated type header, `sys_io` as a plugin, CI builds it |
| 3 | `feat/plugin-dirs` | datacrumbs | `DATACRUMBS_PLUGIN_DIRS`, `datacrumbs_add_plugin()` |
| 4 | `feat/plugin-runtime-attach` | datacrumbs, datacrumbs-utils | run-time attach and naming for custom targets, cookies, `targets` schema, `auto:` resolution, signing-service check |
| 5 | `feat/local-mode` | datacrumbs, datacrumbs-utils | Unix-socket signing with `SO_PEERCRED`, munge optional |
| 5b | `feat/sysio-offsets` | datacrumbs | the old fork's `sys_io` changes, on the cookie-based `sys_io` |
| 5c | `fix/auto-realpath` | datacrumbs-utils | sign a uprobe target as the real file: `auto:` and explicit paths that end in a symlink are canonicalized (the manager opens targets with `O_NOFOLLOW`) |
| 5c | `test/symlinked-binaries` | datacrumbs | CI signs and traces targets reached through a symlinked soname and a symlinked path |
| 5d | `fix/pid-tid` | datacrumbs | the writer writes the process id as `pid` and the thread id as `tid` (it had them swapped); CI checks a second thread's events |
| 5e | `fix/file-metadata` | datacrumbs | file-name records (`"name":"SH"`, `"cat":"M"`) that are there and right. The writer dropped every one (since `0a49ef6` no probe registers their event id); `file_map`'s key was declared 4 bytes shorter than the struct its callers pass, so the server read most names from the wrong place (the old fork too: 25–33% of the names in its traces are wrong); and the writer dropped punctuation (`libstdc++` became `libstdc`). CI checks that a read's `fhash` resolves to the exact path and that every record's path hashes to its hash. Checked on the GPU node 2026-12-21 |

PRs for 1–5e are open inside the forks (datacrumbs #1–#9, datacrumbs-utils #1–#4) and, as drafts,
upstream (llnl-asr/datacrumbs #190–#198, llnl-asr/datacrumbs-utils #3–#6; 2026-12-21). The old
fork's own `feat/sysio-offsets` (`ede125b`) is kept as `legacy/feat/sysio-offsets`. Before the
upstream drafts leave draft: point `cmake/datacrumbs_utils_compatibility.cmake` back at the
upstream utils repo, and raise an upstream bug left as is: in cluster mode the runtime reports its probe state without a
munge credential, so the manager rejects it (local mode is not affected).

GDSight side, on the top branch:

| # | where | content |
|---|---|---|
| 6 | gdsight | move the probes into `tracer/plugin`; convert `SEC()` targets and event ids to cookies; decode headers to a registered decoder; a CMake build that fetches pinned DataCrumbs and datacrumbs-utils with `DATACRUMBS_PLUGIN_DIRS` |
| 7 | gdsight | `gdsight-trace` ([gdsight-trace.md](gdsight-trace.md)): sign the probe set, start the tracer, run the app, stop, save the trace. Built and tested 2026-12-21. Saving the files' extent maps with the trace is not in it yet |
| 8 | gdsight | which file a cuFile call used: every cuFile I/O call and batch entry records its handle (`fh`), and `cuFileHandleRegister` the handle and the registered file's `dev` (as `stat(2)` gives `st_dev`) and `ino`; `check_trace.py` checks them against the test program's `fstat`, and checks the `SH` records. Checked on the GPU node 2026-12-21 with 5e ([analyzer.md](analyzer.md), tracer gaps) |

## Validation

- Upstream CI builds with `sys_io` and a minimal test plugin enabled.
- On a GDS node, trace the same workloads with the old build and the plugin build, and compare
  per-layer event counts, field values, corr_id coverage and the attribution results, after the
  rename table above. Baselines: DataCrumbs `d1da43f` (`legacy/develop`) for the full probe set,
  and gdsight v1.1.0 (`4b24f79`) for the paper's results.
- The batch probes use `bpf_loop`, which needs Linux 5.17 or later to load (5.15 is enough to
  build).

## Upstream build bugs found on an Ubuntu 22.04 host

All four are fixed in step 1 (`fix/build-portability`); the workarounds are needed only to build
upstream `develop` itself.

1. Kernel-header detection: `DATACRUMBS_KERNEL_UNAME_R` is empty (the warning reads "not found
   for in /usr/src"), and the candidates do not include Ubuntu's
   `/usr/src/linux-headers-<release>`. Workaround: `-DDATACRUMBS_KERNEL_HEADERS_PATH=...`.
2. json-c is linked as a bare `-ljson-c` without its library directory, so linking fails unless
   json-c is in a system library path. Workaround: `LIBRARY_PATH`.
3. The always-run `datacrumbs_bpf_force_clean` target deletes the BPF objects and skeleton on
   every build, and Ninja does not regenerate them, so a second `cmake --build` leaves them
   missing and `cmake --install` fails. Workaround: one clean configure, build and install.
4. Stale docs: `docs/build.rst` says `datacrumbs` fetches `datacrumbs-utils` with
   `ExternalProject_Add` (the code does not); `docs/node_local_installation.md` and
   `datacrumbs-utils/docs/systems/*` describe the earlier BCC-based tool.

## Building without root

With bpftool, libbpf, json-c and munge installed outside the system paths (as shared software or
modules; `module load` does not take effect in non-interactive shells), set the paths directly:

```bash
B=/path/to/bpftool                                # bpftool 7.5.0, libbpf 1.5.0
J=/path/to/json-c                                 # json-c 0.16
export MUNGE_ROOT=/path/to/munge                  # munge 0.5.15
export PATH=$B/sbin:$PATH
export PKG_CONFIG_PATH=$B/lib64/pkgconfig:$J/lib/pkgconfig:${PKG_CONFIG_PATH:-}
export CMAKE_PREFIX_PATH=$J:$B:${CMAKE_PREFIX_PATH:-}
export LD_LIBRARY_PATH=$B/lib64:$J/lib:$MUNGE_ROOT/lib:${LD_LIBRARY_PATH:-}
export LIBRARY_PATH=$J/lib:$B/lib64:$MUNGE_ROOT/lib:${LIBRARY_PATH:-}

unset LIBRARY_PATH   # not needed from step 1 on

# GDSight's tracer: fetches the pinned DataCrumbs and datacrumbs-utils, builds both with the plugins
cmake -S tracer -B build/tracer -G Ninja -DCMAKE_INSTALL_PREFIX=$HOME/gdsight
cmake --build build/tracer
```

The build host had Ubuntu 22.04, Linux 5.15 with BTF, clang 14 and gcc 11, and no sudo, so the
runtime (which needs root) could not be started there; GDS runs need a GDS node.

Checked on that host (2026-12-19), with a fresh build directory, before the CUDA copies became their
own plugin and the host configs one (`cuda-copies.yaml` is now `cudamem.yaml`, `gdsight_marker` is
`gdsight_transport`):
- The build fetches both commits and builds all four plugins (`gdsight_cufile` 16,
  `gdsight_marker` 17, `gdsight_nvme` 18, `sys_io` 19). The manifest lists GDSight's 20
  programs with their sections. The linked object defines each shared map once. A second
  build compiles nothing.
- Signing in local mode, with a manager running as the user and a test secret. Stub
  `libcufile.so.0`, `libcudart.so.12` and `libcuda.so.1` under `CUDA_HOME` carried the probed
  symbols. With `cuda-copies.yaml` added, `gdsight-nvfs.yaml` signed with 54 functions and
  `gdsight-p2pdma.yaml` with 52. That includes `sys_io`'s 23, whose `fread`/`fwrite` resolve to
  the system libc. All 50 GDSight uprobe targets resolved through `auto:`. A program named under
  the wrong plugin is rejected.
- The verifier and attaching need root: see the next section.

## Checked on a GPU node (2026-12-20)

Chameleon `rtx_6000` node (CHI@UC): Quadro RTX 6000, driver 560.35.05, CUDA 12.6, Ubuntu 24.04,
Linux 6.8 with BTF. It has no NVMe and no `nvidia_fs`, so cuFile runs in compatibility mode (POSIX
I/O on ext4), and the NVMe, nvidia-fs and P2PDMA layers were not exercised: that needs a GDS node
(liqid). The test kit is `tracer/test`: `gds_probe_check.c` calls every probed function with
known arguments and writes what it did, `check_trace.py` checks a trace against that and compares
two traces, `node_check.sh` builds, signs, traces and checks.

- Build from GitHub at the pinned pair, and signing through `auto:` with no workaround.
- The verifier accepts every program. All targets attach except those the node lacks (NVMe,
  nvidia-fs, `cuMemcpyBatchAsync*` before CUDA 12.8); those are reported and the rest runs.
- Every call of the test program is in the trace with its exact arguments: 33 of 33, covering
  all cuFile calls (sync, async, batch entries and completions, buffer registration) and the 13
  CUDA copies. No events lost (about 220,000 per run).
- Correlation: kernel events on the calling thread and, through the per-process path, on other
  threads during the call (cuFile's I/O thread; a helper thread's reads) carry the call's
  corr_id. No kernel event has a corr_id without a call. A `cuFileWriteAsync` whose I/O runs after
  the call returns has no correlated events: a limit of the time basis, as before.
- Old build (`d1da43f`) against the plugin build, on the test program and `gdsio` modes 0, 2, 5
  and 6: cuFile event counts and bytes are identical, and `sys_io` agrees on the workload's
  `pread64`, `pwrite64`, `fread`, `fwrite` and `fsync` (`openat`/`read`/`close` vary between runs
  of CUDA and cuFile start-up). The old build had to run without NVMe, nvidia-fs and CUDA copy
  probes, since it aborts when any target fails to attach.

Found and fixed:
- `auto:` resolved CUDA libraries to their soname symlinks, which the manager refuses (step 5c).
- The trace writer had `pid` and `tid` swapped (step 5d): it wrote the lower 32 bits of
  `bpf_get_current_pid_tgid()` (the thread id) as `pid` and the upper 32 (the process id) as `tid`.
  DFTracer, where the writer comes from, and DFAnalyzer, which reads these traces, use
  pid = `getpid()`, tid = `gettid()`. Upstream since `ab3cdc0` (2025-08-03), still in `develop`
  `735b549`, and in the old fork, so every GDSight trace before the fix has it: events of a
  program's main thread are right (thread id = process id), those of its other threads are
  swapped. GDSight's own correlation was not affected (its BPF code splits the value correctly).
  `check_trace.py` tells the two layouts apart; checked on the node with the fix (run7).
- Batch completions with a zero cookie were dropped, in the old probes too: `gdsio` numbers its
  slots 0–3 and lost a quarter of them, and a caller that leaves cookies unset would get none.
  The plugin now records them (256 of 256 in `gdsio -x 6`).

Found, not changed:
- What gets traced: GDSight builds DataCrumbs with `DATACRUMBS_TRACE_ALL_PROCESSES_OPT=ON`
  (`tracer/CMakeLists.txt`), so every thread of every process is traced. Without it, DataCrumbs
  traces only threads that called `datacrumbs_start` (its `pid_map` is keyed by thread id, and the
  preload constructor runs on the main thread only), which would miss cuFile's I/O threads. If
  step 7 should trace one wrapped app with all its threads instead of the whole machine, keying
  `pid_map` by process id would be a further stack step (not started; the user's call).
- The tracer build needs bpftool 7.5.0 and libbpf 1.5.0, which distributions do not ship; on the
  node they were built from source as DataCrumbs' CI does. Step 7 or the README has to cover it.

Observed, not a problem: cuFile's driver start-up enumerates devices through libudev
(`udev_enumerate_scan_devices`), which opens every `/sys` path one component at a time. On this
node that was about 200,000 `openat` calls before the program's first cuFile call, most of a
short run's `sys_io` events; the liqid e37 `zarr_gdsstore` trace has 20,785 of 56,299. The tracer
records them correctly and lost no events; analysis of a workload's I/O can skip start-up.

## Checked in a virtual machine (2026-12-22)

After the renames above (`cudamem`, `nvme`, one `p2pdma.yaml`, one host config), the build was run in
QEMU (software emulation) with the drive as QEMU's emulated NVMe device and ext4 on it. There was no
GPU: small stand-in libraries took the place of `libcufile`, `libcudart` and `libcuda`.

**Kernels.** Eight Ubuntu kernels: 5.19, 6.2, 6.5, 6.8, 6.11, 6.14, 6.17 and 7.0. The stand-in cuFile
reads and writes with `pread` and `pwrite`.

- The verifier accepts every program on all eight, and everything attaches except the three
  nvidia-fs functions and the P2PDMA functions that kernel does not have (one of the two; both on
  5.19, which Ubuntu built without P2PDMA).
- `gds_probe_check`: PASS, 33 of 33 records on each, including the 13 CUDA copies through
  `gdsight_cudamem`.
- P2PDMA (all but 5.19): 16 reads of 1 MiB with `O_DIRECT` into P2PDMA memory (the drive's controller
  memory buffer) gave 32 NVMe commands and 32 `pci_p2pdma_map_segment` events up to 6.14, or 32
  `__pci_p2pdma_update_state` events on 6.17 and 7.0, all with the read's corr_id.
- NVMe: for all nine cuFile I/O calls, the commands carrying the call's corr_id add up to exactly
  the bytes it asked for. That includes a read split over four worker threads.

**nvidia-fs.** Ubuntu's `6.8.0-1073-nvidia` kernel, with the NVMe driver and the `nvidia-fs` 2.28.4
module it ships. The stand-in cuFile drove that module through its ioctls (map a buffer, read,
write), and a small module took the place of `nvidia.ko`: the "GPU" buffer was host memory, so the
data could be checked.

- All three nvidia-fs functions attach.
- 8 reads of a registered buffer, 4 of an unregistered one and 2 writes, 1 MiB each: the data is
  right, and each call has one `nvfs_io_start_op`, two `nvfs_get_p2p_dma_mapping` and two NVMe
  commands of 1 MiB in total, all with its corr_id.
- `nvfs_mgroup_pin_shadow_pages` fires when a buffer is mapped: once for the registration, and once
  inside each call on the unregistered buffer. It is not a sign of host staging, as earlier versions
  of these files said.

**The real cuFile library.** `libcufile` 1.14.1 from the `nvidia-cufile-cu12` wheel, attached by path
as the README describes. Without a GPU its calls return errors, but each one is recorded with the
right size, offset and buffer.

This does not replace a GDS node: real cuFile I/O through NVMe to a GPU's memory is still unchecked
with this build.

## Where things are

- GDSight's probes before the move: `etc/datacrumbs/plugins/custom_probes/{cufile,nvidiafs,block,p2pdma}`
  and `gdstrace_corr.bpf.h` in the old fork. main's submodule pins `4b24f79`; the newest set is
  `d1da43f` (branch `legacy/develop` in `izzet/datacrumbs`).
- The old fork is `izzet/datacrumbs-old`; all its branches, and every commit gdsight has pinned,
  are also in `izzet/datacrumbs` (old `develop` as `legacy/develop`).
