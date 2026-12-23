# gdsight-analyze

Reads one GDSight trace and reports what happened to each kind of I/O operation, across the
layers: for each process, how many operations on how many threads, the bytes they asked for, the
route they took (through GDS, staged, around cuFile), and what the NVMe device did for them, with
the basis each command was attributed on and how many could not be. It reports; it does not
diagnose (GIOmeter does). The design is in [docs/design/analyzer.md](../docs/design/analyzer.md).

```
pip install ./analyzer
gdsight-analyze TRACE.pfw.gz              # text
gdsight-analyze --json out.json TRACE     # text, and the same numbers as JSON
gdsight-analyze --json - TRACE            # JSON only
```

It reads traces written by `gdsight-trace` from a `tracer/` build. Older traces (the paper's,
from the DataCrumbs fork) use other event names and have pid and tid swapped; it refuses them and
says why. Exit status 0, or 2 for a trace it cannot read.

It needs Python 3.9 or later and `dftracer-utils`, pinned to a development pre-release (wheels for
Linux x86_64 and aarch64 with glibc 2.28 or later, and macOS arm64). dftracer-utils keeps an
index of the traces it reads under `$XDG_CACHE_HOME/gdsight/dftindex` (by default
`~/.cache/gdsight/dftindex`); it can be deleted at any time.

## What it prints

```
process 77414
  cuFileRead  route=direct_staged  file -
    ops=200 threads=1 time=0.188 s  requested=200.0 MiB  sizes: 1 MiB x200
    device: cmds=200 bytes=200.0 MiB (1.00x)  basis: corr_id 200
  pread64  route=posix  file -
    ops=2000 threads=8 time=0.136 s  requested=5.9 MiB  sizes: 3 KiB x2000
    device: cmds=2000 bytes=15.6 MiB (2.67x)  basis: thread 2000
```

- **Operations**: cuFile reads and writes (sync and async), the entries of cuFile batches, and the
  POSIX data calls (`read`, `pread64`, `write`, `pwrite64`, the vector forms, `fread`, `fwrite`)
  a process makes outside any cuFile call. The calls cuFile makes for its own calls are not
  operations: they are evidence for the call's route.
- **time**: wall time during which at least one operation of the group was in flight.
- **file**: the path, from the trace's file-name records, for POSIX calls; for cuFile calls the
  inode and device of the registered file. `-` when the trace does not say. Files that do not
  look like data (libraries, `/proc`, `/sys`, configuration) and got no device commands are
  folded into one "other files" line.
- **device**: the NVMe commands attributed to the group, their bytes, and bytes over requested
  bytes. Each command goes to one operation, on the first basis that places it:
  - `corr_id`: the command's corr_id names an operation, and its sync bit says the id is valid;
  - `thread`: the operation open on the command's thread when it was issued;
  - `sole`: the only operation of the process in flight then.

  The entries of one batch count as one operation for these bases: they share its corr_id and
  are in flight together. Only addresses can tell them apart: the address basis (a command's
  sector, through the file's extent map, to the operation that covers it) needs extent maps,
  which `gdsight-trace` does not record yet.
- **route**: `direct` (GPU memory mapped for DMA), `direct_staged` (mapped, then copied to the
  application's buffer), `host_staged` (through host memory), `posix` (around cuFile), or
  `unknown`, from the kernel-route markers, CUDA copies and nested system calls under each call;
  GIOmeter's rules.

## Tests

```
cd analyzer
python -m unittest discover -s tests
```

`tests/test_analyzer.py` runs on tiny hand-written traces, one per basis, reason, route and file
case. `tests/convert_old.py` converts a trace from before the plugin build (names, and pid and
tid) so stored traces can be compared with GIOmeter and the paper's scripts; it is not installed.
