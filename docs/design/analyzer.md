# analyzer: what happened to each I/O operation, across the layers

Status: design agreed (2026-12-21). The first version is built (2026-12-21, `analyzer/`): load,
operations, routes, files, the `corr_id`, thread and sole bases, text and JSON; not yet the
address basis, which needs extent maps (build order below). Replaces the earlier `gdsight-report`
proposal, which was a bash front end over standard-library Python with a Darshan-shaped report.

## What it is, and what it is not

`analyzer/` is a Python package that reads one GDSight trace and reports, for each process and each
kind of I/O operation: how many operations, on how many threads, how many bytes they asked for, the
path they took (through GDS, staged, around cuFile), and what the device did for them: commands,
bytes and the amplification. Each device command is attributed to an operation, and the report
says on which basis (address, `corr_id`, thread and time) and how many could not be attributed, and
why.

It reports; it does not diagnose. It prints no verdict, ranking or fix: that is GIOmeter's job
(`giometer diagnose`), which reads the same traces. GDSight answers "where did the bytes and the
time go, per operation, across the layers"; GIOmeter answers "what should I change".

The scripts in `tools/` stay, for reproducing the paper.

## Usage

```
gdsight-analyze [-x EXTENTS] [--json FILE|-] TRACE.pfw.gz
```

(`-x` comes with the address basis, build step 4.)

`gdsight-analyze` is the package's command (a Python console script; no bash wrapper). It finds the
files `gdsight-trace` saves beside a trace (below) by name; `-x` names an extent-map file for a
trace made another way. Text goes to stdout; `--json` also writes the same numbers as JSON, for
scripts and notebooks. Exit status 0, or 2 for a trace it cannot read.

It runs anywhere: a laptop with the trace and its companion files is enough. Installing it does not
need the tracer's toolchain (`pip install ./analyzer` from a checkout).

## What it prints

The output follows GIOmeter's: lowercase section names, `yes`/`-` for what the trace has, with how
to record what it lacks, one block per kind of operation, and a footer with the time taken.

Illustration: the KvikIO retrieval mix (200 cuFile reads of 1 MiB and 2,000 POSIX reads of 3 KiB
that KvikIO sends around cuFile), from a stored trace of the paper's runs, `rag_c0`, converted to
the plugin build's names and ids (`analyzer/tests/convert_old.py`). The trace has no extent map, so
the address basis is not measured. Shortened: the process's other small reads and writes (of
libraries, `/proc`, `/sys`) are left out.

```
trace  rag_c0.pfw.gz  (40454 events)

layers
  yes cufile        cuFile calls
  yes sys_io        system calls
  yes kernel route  P2PDMA mappings
  yes nvme          NVMe commands, with corr_id and sync
   -  cuda copies   (gdsight-trace -p cuda-copies)
   -  extent map    (not recorded by gdsight-trace yet: address basis not measured)

process 77414
  cuFileRead  route=direct_staged  file -
    ops=200 threads=1 time=0.188 s  requested=200.0 MiB  sizes: 1 MiB x200
    device: cmds=200 bytes=200.0 MiB (1.00x)  basis: corr_id 200
  pread64  route=posix  file -
    ops=2000 threads=8 time=0.136 s  requested=5.9 MiB  sizes: 3 KiB x2000
    device: cmds=2000 bytes=15.6 MiB (2.67x)  basis: thread 2000
  pread64  route=posix  2 other files
    ops=2 threads=1 time=0.000 s  requested=1.6 KiB  sizes: 784 B x1  840 B x1
    device: cmds=0

other processes  96, with 5985 POSIX calls and no device commands

device
  nvme  cmds=2201 bytes=215.6 MiB  (read 2201, write 0)
  attributed  address -  corr_id 200  thread 2000  sole 0
  not attributed  1  (another process)

[read 0.23 s, analyze 0.07 s, 40454 events]
```

Read top to bottom it is the paper's argument for this case, without a verdict: GDS's own view
sees the 200 good reads; the 2,000 reads around it cost 2.67 times their size at the device.

`file -` means the trace does not say which file: in this old trace cuFile calls carry no file
at all, and the 2,000 POSIX reads of the data file have no file hash either (the fork looked a
descriptor's file up per thread, and KvikIO reads on threads other than the one that opened the
file; the plugin build looks it up per process). The two other reads have hashes that resolve to
paths (a shared library and a short name). See the tracer gaps below. `time` is the wall time
during which at least one operation of the group was in flight (GIOmeter prints 0.597 s for the
POSIX group: it adds up the calls' durations). The route is `direct_staged` because the system
calls cuFile makes inside each call read into a buffer other than the application's.

## How it works

It is built on dftracer-utils, the DFTracer trace library (DataCrumbs writes the same format):
`TraceViewer` reads a `.pfw.gz` into a columnar table with every `args` field as a column, through
a record schema for DataCrumbs' file hashes and names (below). Filtering is done in the library;
the attribution itself walks the few filtered rows in Python (the library's joins were too slow
for it, below). On a 4.3-million-event trace it takes 6.4 s in all, 1.7 s of it reading (GIOmeter,
C++, takes 9.9 s).

1. **Load.** One scan of the trace. Each operation gets a file identity where the trace has one:
   the file hash, its path through the trace's `SH` records, and for cuFile calls the file behind
   the handle (tracer gap 2 below).
2. **Operations.** One row per operation: cuFile reads and writes (sync and async), batch entries
   (`cuFileBatchIOSubmit`), POSIX data calls from `sys_io` (`read`, `pread64`, `preadv`, `write`,
   `pwrite64`, ...), CUDA copies. Columns: process, thread, start, end, file, offset, size,
   `corr_id`, buffer.
3. **Routes.** Each operation's path, from the layers around it. The names and rules follow
   GIOmeter's: `direct` (the drive DMAs into the caller's GPU buffer, seen as nvidia-fs or P2PDMA
   events with the call's `corr_id`), `direct_staged` (the DMA goes to cuFile's own GPU buffer and
   is copied to an unregistered destination), `host_staged` (cuFile reads into host memory first:
   the compatibility path), `posix` (a POSIX call outside any cuFile call, around cuFile), and
   `unknown` (the trace lacks the layers to tell).
4. **Attribution.** Each NVMe command (`nvme_setup_cmd`) goes to one operation, trying in turn:
   - *address*: its sector, through the file's extent map, to the operations whose byte range
     covers it (an interval join on the drive's sectors, then on the file's offsets);
   - *`corr_id`*: only when the command's `sync` bit says the id is valid (a hash join);
   - *thread*: the operation open on the command's thread at its start time (an interval join by
     thread);
   - *sole*: the only operation of the process in flight at that time.

   The entries of one batch count as one operation for the `corr_id` and time bases: they share
   the submit's `corr_id` and are in flight together, so only addresses tell them apart. Without
   this, `nixl_scatter`'s 2,197 batch commands (issued on cuFile's worker threads, without a
   valid `corr_id`, while a whole batch is in flight) go unattributed, as in GIOmeter.

   The order is the paper's composition (`tools/compose_score.py`): address first, time only where
   its key is valid. Commands left over are counted by reason: another process, no operation in
   flight, several candidates.
5. **Report.** Group by process, operation, route and file; print; optionally write JSON.

The logic is ported from the scripts that do each part today: `xlayer_amp.py`, `lba_match.py`,
`posix_addr_attr.py`, `batch_addr_attr.py`, `write_addr_attr.py`, `compose_score.py`,
`classify_commands.py`, and GIOmeter's `ops` (the thread and sole rules, the routes).

## What it needs from the tracer

Four gaps, found while designing this. The address basis needs all four; the other bases need
none of them, but the report's per-file grouping needs 1 and 2.

1. **File paths.** Traces from the new build have no `SH` records, so file hashes cannot be turned
   into paths. Upstream DataCrumbs commit `0a49ef6` removed the registration of the metadata event,
   and the writer silently drops events it has no registration for (in a test run, 220,400
   events collected, 213,742 written). *Fixed 2026-12-21*: DataCrumbs `fix/file-metadata`
   writes them again. Fixing it showed two more bugs, fixed on the same branch: the server read
   most names from the wrong place in its BPF map (the old fork too: 25–33% of the names in the
   paper's traces are wrong), and the writer dropped punctuation from them. Each record's path
   now hashes to its hash, which `tracer/test/check_trace.py` and DataCrumbs' CI check. On the
   GPU node: 6,820 records, 6,819 right and 1 path the probe could not read (written as `""`).
   A trace's names can be checked the same way: the analyzer should treat a name whose hash
   does not match as unknown.
2. **Which file a cuFile call used.** cuFile calls record buffer, offset, size and `corr_id`, but
   not the file. The paper's experiments read one data file named on the command line, so the
   scripts never needed it; a workload reading many files does. *Fixed 2026-12-21*: every cuFile
   I/O call and batch entry records its handle (`fh`), and `cuFileHandleRegister` the handle and
   the device (`dev`, as `stat(2)` gives `st_dev`) and inode (`ino`) of the file behind the
   descriptor. The extent maps carry device and inode too, so the two match without paths.
   Checked on the GPU node against the test program's `fstat`.
   POSIX calls had the same problem in a weaker form: in `rag_c0` the 2,000 reads of the data
   file carry no file hash. The fork's `sys_io` looked a descriptor's file up by thread, and
   KvikIO reads on threads other than the one that opened the file. The plugin build looks it up
   by process (DataCrumbs `feat/sysio-offsets`, 2026-12-19).
3. **Which drive.** `nvme_setup_cmd` records the sector but not the drive. With more than one NVMe
   drive, a sector is ambiguous. Add the device number to the NVMe probe.
4. **Extent maps.** The address basis needs each data file's extent map, taken on the traced
   machine after the run. `gdsight-trace` would save it beside the trace:

   | file | what |
   |---|---|
   | `X.pfw.gz` | the trace (as now) |
   | `X.log` | the tracer's log (as now) |
   | `X.extents` | new: for each file named with `-x FILE` (repeatable), its path, device and inode, the partition's first sector and its FIEMAP extents, taken right after the app exits |
   | `X.info` | new: command, host, start and end, config, probes not attached; `key: value` lines |

   A file the app deletes before it exits has no extent map; the report says so. Files on RAID or
   LVM have extents on the virtual device, not the NVMe drive; the address basis does not cover
   them in the first version.

## Layout

```
analyzer/
  pyproject.toml          # package and the gdsight-analyze command; dftracer-utils pinned
  README.md
  src/gdsight/analyzer/
    cli.py                # gdsight-analyze
    load.py               # the trace, through dftracer-utils
    ops.py                # operations, commands, markers, copies
    attribute.py          # the bases, routes
    extents.py            # extent maps: sector to file offset (step 4)
    report.py             # text and JSON
  tests/
    test_analyzer.py      # tiny hand-written traces in the new format, each with a known answer
    convert_old.py        # an old trace in the new form, for comparisons (not installed)
```

## dftracer-utils

What it gives: reading and indexing gzip traces, columns for `args`, filters and group-bys, the
hash join (`corr_id`) and the interval join (thread and time, address), several files at once, and
speed. It is maintained by the group that maintains DataCrumbs and DFTracer.

What to watch:

- `TraceViewer` and the interval join are only in the development pre-releases
  (`0.0.14.postN.dev0`); the stable 0.0.14 (2026-10-10) has neither. The analyzer pins one exact
  version until a stable release has them.
- The API is young and changing quickly. The tests below check numbers, not only that the code
  runs, so an upgrade that changes behaviour fails loudly.
- Behaviours that caught the prototype: a filter `x != 1` drops rows where `x` is missing (SQL
  semantics), series are not iterable, and joins drop the right side's key columns.
- Wheels exist for Linux x86_64 and aarch64 (glibc 2.28 or later) and macOS arm64.
- DataCrumbs is not quite DFTracer's format. Its file-name records carry `args.hash` and
  `args.value` (DFTracer's: `args.name` and `args.value`), and an event's `fhash` is an integer
  in `args` (DFTracer's: a string). The built-in `dftracer` schema reads neither: `fhash` comes
  back as null and the `strings` row set fails. The analyzer registers a schema on `generic`
  (`load.py`) that reads `args.fhash` as an integer column and the names as a `filenames` row set.
- The interval and as-of joins took about 28 s for 4.2 million CUDA copies against 16,685 cuFile
  calls on one thread (`f5big`); a merge in Python over two columns takes about 2 s.
- By default the library writes its index into a hidden `.dftindex` folder beside the traces it
  reads (20 MB for a few traces). The analyzer puts it under `$XDG_CACHE_HOME/gdsight/dftindex`.

## Testing

- **Unit tests** on tiny hand-written traces in the new format (as GIOmeter's `smoke.pfw`), one
  per basis, route and reason for not attributing (`tests/test_analyzer.py`, 11 tests). To run in
  CI (`checks.yml`), build step 5.
- **Against GIOmeter** on the same traces, for what both compute (operations, threads, bytes,
  routes, the `corr_id` and thread bases): the stored E37 traces and the KvikIO, NIXL and
  write cases, with pid and tid swapped by hand.
- **Against the paper's scripts** on the same traces: `xlayer_amp.py`, `compose_score.py`.
- **The address basis on a GDS node**, where the data files exist: against `lba_match.py`,
  `posix_addr_attr.py`, `batch_addr_attr.py` and `classify_commands.py` on the same trace and file,
  then the paper cases end to end with `gdsight-trace -x`.

Real traces are not committed for these tests; they run from wherever the traces are stored.

First comparison (2026-12-21), stored traces converted with `convert_old.py` (which also gives
each `pread64` and `pwrite64` the offset and buffer of the old libc probe around it, as the plugin
build's `sys_io` records them). GIOmeter reads the old form (ids swapped back) and, since
2026-12-21, the new one; it gives the same numbers on both, except where noted.

| trace | analyzer | GIOmeter | `xlayer_amp.py` |
|---|---|---|---|
| `rag_c0` | cuFileRead 200, route `direct_staged`, 200 cmds by `corr_id`, 1.00x; pread64 2,000 on 8 threads, 2,000 cmds by thread, 2.67x; 1 not attributed | the same counts, bytes and route (POSIX amplification printed 2.66x). On the new form it finds no POSIX reads: it counts a system call only on a known data file, and these have no file hash (above), so their commands go to the cuFile reads (1,849, 1.06x) | 1,835 cmds to the cuFile reads, 1.064x: it uses `corr_id` without the `sync` bit, so the POSIX reads' commands, which carry a stale `corr_id`, count for cuFile |
| `kvikio_default` | cuFileRead 256, 1,024 cmds by `corr_id`, 1.00x, route `direct` | the same | the same: 1,024 cmds, 4 per call |
| `nixl_scatter` | 2,200 batch entries, route `direct`, 2,200 cmds (3 `corr_id`, 2,197 sole, the batch as one operation), 1.05x | 3 cmds; 2,197 not attributed; 34 entries `direct` and 2,166 `unknown` (the markers of a batch go to one of its entries) | (batches not covered) |
| `f5big` | 21,485 cmds by `corr_id` | | |

## Build order

1. Tracer gaps 1 to 3 (paths, the file of a cuFile call, the drive). 1 and 2 are done and were
   checked on a GPU node (2026-12-21); 3 needs a node with NVMe.
2. The package with load, operations and the `corr_id`, thread and sole bases; text report.
   Checked against GIOmeter and `xlayer_amp.py` on stored traces. Needs no node. Done
   2026-12-21.
3. Routes, files, JSON. Done 2026-12-21 (files: paths for POSIX calls, inode and device for
   cuFile calls; a per-file section across operations is not in it).
4. `gdsight-trace -x` and `X.extents`, then the address basis. Needs a GDS node.
5. README, AGENTS.md, CI.

## Decisions

- **Traces from the new build only** (2026-12-21). This replaces the 2026-12-19 plan of an
  old-to-new event-name table in the analysis: pid and tid are read as written, so an old trace
  with its names translated would still give wrong per-thread numbers without saying so.
  `gdsight-analyze` rejects old traces by their event names and says why. The tests convert the
  old traces they use (names, and pid and tid); that helper is not installed.
- **Names** (2026-12-21). Folder `analyzer/`, command `gdsight-analyze`, distribution
  `gdsight-analyzer` (not `gdsight`, which would clash with other GDSight projects' packages).
  The import package is `gdsight.analyzer`, in a `gdsight` namespace package (no
  `gdsight/__init__.py`), so other `gdsight-*` distributions can add `gdsight.*` modules
  without sharing a file.
- **dftracer-utils** (2026-12-21): a development pre-release is fine. One exact version is
  pinned; it moves when a fix or a stable release with the needed API is wanted.

## Not in the first version

- Diagnosis: verdicts, rankings, fixes (GIOmeter).
- Nsight inputs.
- Several traces at once, to compare runs.
- Time series (bytes over time).
