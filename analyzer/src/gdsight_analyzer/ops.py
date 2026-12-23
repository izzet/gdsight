"""The records the analysis works on, taken from a loaded trace.

Operations are the I/O calls of the application: cuFile reads and writes (sync and async), the
entries of cuFile batches, and POSIX data calls (read, pread64, write, ...) that a process makes
outside any cuFile call. The POSIX calls cuFile makes for its own calls are not operations; they
count as the cuFile call's nested reads (the route needs them).

Times are microseconds, as the trace has them.
"""

from __future__ import annotations

import bisect
import collections
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .load import Trace, columns

CUFILE_IO = {"cuFileRead", "cuFileWrite", "cuFileReadAsync", "cuFileWriteAsync"}
BATCH_SUBMIT = "cuFileBatchIOSubmit"
BATCH_STATUS = "cuFileBatchIOGetStatus"
READ_CALLS = {"read", "pread64", "readv", "preadv", "preadv2", "fread"}
WRITE_CALLS = {"write", "pwrite64", "writev", "pwritev", "pwritev2", "fwrite"}
NVME_ISSUE = "nvme_setup_cmd"
# Kernel-route markers: GPU memory mapped for DMA, or data staged through host bounce pages.
GPU_MAPPED = {"pci_p2pdma_map_segment", "__pci_p2pdma_update_state", "nvfs_get_p2p_dma_mapping"}
HOST_BOUNCE = {"nvfs_mgroup_pin_shadow_pages"}


@dataclass(eq=False)
class Op:
    layer: str  # "cufile" or "posix"
    name: str  # the call; a batch entry is named cuFileBatchIOSubmit
    pid: int
    tid: int
    start: int
    end: int
    size: int  # bytes requested
    write: bool
    offset: Optional[int] = None
    buf: Optional[int] = None
    corr: Optional[int] = None
    fh: Optional[int] = None  # cuFile handle
    fhash: Optional[int] = None  # file hash (system calls)
    entry: bool = False  # an entry of a cuFile batch
    # Filled in by attribute.analyze.
    cmds: int = 0
    dev_bytes: int = 0
    basis: collections.Counter = field(default_factory=collections.Counter)
    gpu_mapped: int = 0  # kernel-route events that mapped GPU memory for it
    host_bounce: int = 0  # nvidia-fs staged it through host pages
    nested_reads: int = 0  # system calls cuFile made for it
    nested_with_buffer: int = 0  # ... whose buffer the trace records
    nested_into_buffer: int = 0  # ... whose buffer is the application's
    copies_dtod: int = 0
    copies_htod: int = 0
    copies_other: int = 0
    copy_bytes: int = 0
    registered: bool = False
    route: str = "unknown"
    route_basis: str = ""


@dataclass
class Command:
    pid: int
    tid: int
    ts: int
    size: int
    op: Optional[int]  # 0 read, 1 write
    sector: Optional[int]
    corr: Optional[int]
    sync: Optional[int]


@dataclass
class Records:
    ops: List[Op]
    commands: List[Command]
    marks: List[Tuple[str, int, int, int, Optional[int]]]  # (name, pid, tid, ts, corr)
    copies: List[Tuple[str, int, int, int, int, int, str]]  # (name, pid, tid, start, end, size, kind)
    nested: List[Tuple[int, int, int, Optional[int], Optional[int]]]  # (op index, tid, ts, buf, size)
    registrations: List[Tuple[int, int, int, int]]  # (pid, ts, buf, size)
    handles: Dict[int, Tuple[int, int]]  # cuFile handle -> (dev, inode)
    other_syscalls: int = 0  # system calls neither an operation nor nested (no bytes requested)
    copies_total: int = 0  # CUDA copies in the trace; `copies` holds those inside a cuFile call


class OpIndex:
    """Finds operations by corr_id, by thread and time, and by process and time."""

    def __init__(self, ops: List[Op]):
        self.ops = ops
        self.by_corr: Dict[int, List[int]] = collections.defaultdict(list)
        by_thread: Dict[Tuple[int, int], List[int]] = collections.defaultdict(list)
        by_proc: Dict[int, List[int]] = collections.defaultdict(list)
        for i, o in enumerate(ops):
            if o.corr:
                self.by_corr[o.corr].append(i)
            by_thread[(o.pid, o.tid)].append(i)
            by_proc[o.pid].append(i)
        self.threads = {k: self._sorted(v) for k, v in by_thread.items()}
        self.procs = {k: self._sorted(v) for k, v in by_proc.items()}

    def _sorted(self, idx: List[int]):
        idx.sort(key=lambda i: self.ops[i].start)
        starts = [self.ops[i].start for i in idx]
        longest = max(self.ops[i].end - self.ops[i].start for i in idx)
        return starts, idx, longest

    def _open(self, table, key, t: int):
        """Operations of table[key] open at t, latest-starting first."""
        entry = table.get(key)
        if not entry:
            return
        starts, idx, longest = entry
        j = bisect.bisect_right(starts, t)
        while j > 0:
            j -= 1
            o = self.ops[idx[j]]
            if o.start < t - longest:
                break  # no earlier operation can still be open at t
            if o.end >= t:
                yield idx[j]

    def on_thread(self, pid: int, tid: int, t: int, layer: Optional[str] = None) -> int:
        """The operation open on the thread at t (the latest-starting one if several), or -1."""
        for i in self._open(self.threads, (pid, tid), t):
            if layer is None or self.ops[i].layer == layer:
                return i
        return -1

    def in_flight(self, pid: int, t: int) -> List[int]:
        return list(self._open(self.procs, pid, t))

    def covering(self, pid: int, t: int, offset: Optional[int]) -> int:
        """A cuFile operation of the process open at t whose file range (rounded out to 4 KiB)
        holds offset: cuFile's own threads read for a call on threads other than the caller's."""
        if offset is None:
            return -1
        for i in self._open(self.procs, pid, t):
            o = self.ops[i]
            if o.layer != "cufile" or not o.size or o.offset is None:
                continue
            lo, hi = o.offset & ~4095, (o.offset + o.size + 4095) & ~4095
            if lo <= offset < hi:
                return i
        return -1

    def has_process(self, pid: int) -> bool:
        return pid in self.procs


def _int(v) -> Optional[int]:
    return None if v is None else int(v)


def build(trace: Trace) -> Records:
    ev = trace.events
    cats = set(trace.categories)
    ops: List[Op] = []
    registrations: List[Tuple[int, int, int, int]] = []
    handles: Dict[int, Tuple[int, int]] = {}

    # cuFile calls and batch entries.
    if "cufile" in cats:
        cf = ev[ev["cat"] == "cufile"]
        c = columns(cf, "name", "pid", "tid", "ts", "dur", "args.size", "args.offset", "args.buf",
                    "args.corr_id", "args.fh", "args.entry", "args.cookie", "args.dev", "args.ino")
        status = collections.defaultdict(list)  # (pid, cookie) -> completion times
        submits: Dict[Tuple[int, int], int] = {}  # (pid, corr) -> end of the submit call
        entries = []
        for k in range(len(cf)):
            name, pid, tid, ts, dur = c["name"][k], c["pid"][k], c["tid"][k], c["ts"][k], c["dur"][k] or 0
            if name in CUFILE_IO:
                ops.append(Op("cufile", name, pid, tid, ts, ts + dur, _int(c["args.size"][k]) or 0,
                              "Write" in name, _int(c["args.offset"][k]), _int(c["args.buf"][k]),
                              _int(c["args.corr_id"][k]), _int(c["args.fh"][k])))
            elif name == BATCH_SUBMIT and c["args.entry"][k] is not None:
                entries.append(k)
            elif name == BATCH_SUBMIT:
                if c["args.corr_id"][k] is not None:
                    submits[(pid, int(c["args.corr_id"][k]))] = ts + dur
            elif name == BATCH_STATUS and c["args.cookie"][k] is not None:
                status[(pid, int(c["args.cookie"][k]))].append(ts)
            elif name == "cuFileBufRegister" and c["args.buf"][k] is not None:
                registrations.append((pid, ts, int(c["args.buf"][k]), _int(c["args.size"][k]) or 0))
            elif name == "cuFileHandleRegister" and c["args.fh"][k] is not None:
                if c["args.ino"][k] is not None:
                    handles[int(c["args.fh"][k])] = (_int(c["args.dev"][k]) or 0, int(c["args.ino"][k]))
        for times in status.values():
            times.sort()
        for k in entries:
            # An entry is in flight from its submission to the status call that reports it done
            # (the first for its cookie after the submission), else to the end of the submit call.
            pid, ts = c["pid"][k], c["ts"][k]
            corr = _int(c["args.corr_id"][k])
            done = status.get((pid, _int(c["args.cookie"][k])), [])
            j = bisect.bisect_left(done, ts)
            end = done[j] if j < len(done) else submits.get((pid, corr), ts)
            # The entry's opcode is not recorded: a batch's entries are counted as reads.
            ops.append(Op("cufile", BATCH_SUBMIT, pid, c["tid"][k], ts, max(end, ts),
                          _int(c["args.size"][k]) or 0, False, _int(c["args.offset"][k]), None,
                          corr, _int(c["args.fh"][k]), entry=True))

    # System calls: POSIX operations, or reads cuFile made for one of its calls.
    cufile_index = OpIndex([o for o in ops])
    nested: List[Tuple[int, int, int, Optional[int], Optional[int]]] = []
    other = 0
    if "sys_io" in cats:
        sc = ev[(ev["cat"] == "sys_io") & ev["name"].isin(sorted(READ_CALLS | WRITE_CALLS))]
        c = columns(sc, "name", "pid", "tid", "ts", "dur", "args.size", "args.req", "args.offset",
                    "args.buf", "args.fhash")
        for k in range(len(sc)):
            name, pid, tid, ts = c["name"][k], c["pid"][k], c["tid"][k], c["ts"][k]
            offset, buf = _int(c["args.offset"][k]), _int(c["args.buf"][k])
            req = c["args.req"][k] if c["args.req"][k] is not None else c["args.size"][k]
            req = int(req) if req is not None else 0
            i = cufile_index.on_thread(pid, tid, ts)
            if i < 0:
                i = cufile_index.covering(pid, ts, offset)
            if i >= 0:
                nested.append((i, tid, ts, buf, req))
                continue
            if req <= 0:
                other += 1
                continue
            ops.append(Op("posix", name, pid, tid, ts, ts + (c["dur"][k] or 0), req,
                          name in WRITE_CALLS, offset, buf, None, None, _int(c["args.fhash"][k])))

    # NVMe commands, as issued.
    commands: List[Command] = []
    if NVME_ISSUE in trace.names:
        nv = ev[ev["name"] == NVME_ISSUE]
        c = columns(nv, "pid", "tid", "ts", "args.size", "args.op", "args.sector", "args.corr_id",
                    "args.sync")
        for k in range(len(nv)):
            commands.append(Command(c["pid"][k], c["tid"][k], c["ts"][k], _int(c["args.size"][k]) or 0,
                                    _int(c["args.op"][k]), _int(c["args.sector"][k]),
                                    _int(c["args.corr_id"][k]), _int(c["args.sync"][k])))

    # Kernel-route markers.
    marks = []
    route_cats = sorted(cats & {"p2pdma", "nvidiafs"})
    if route_cats:
        mk = ev[ev["cat"].isin(route_cats)]
        c = columns(mk, "name", "pid", "tid", "ts", "args.corr_id")
        marks = [(c["name"][k], c["pid"][k], c["tid"][k], c["ts"][k], _int(c["args.corr_id"][k]))
                 for k in range(len(mk))]

    # CUDA copies made inside a cuFile call: the route needs those. A trace can hold millions of
    # copies, so only their thread and time are read to find those inside a call (dftracer-utils'
    # interval and as-of joins take about 28 s on 4 million copies; this takes about 2). A copy
    # through the CUDA runtime shows twice when the runtime is linked dynamically: the runtime
    # call and the driver call inside it. The runtime call is kept.
    copies = []
    copies_total = 0
    calls_by_thread = collections.defaultdict(list)
    for o in ops:
        if o.layer == "cufile" and not o.entry:
            calls_by_thread[(o.pid, o.tid)].append((o.start, o.end))
    if "cudamem" in cats:
        cu = ev[ev["cat"] == "cudamem"]
        copies_total = len(cu)
        spans = {k: _union(v) for k, v in calls_by_thread.items()}
        keep = []
        if spans:
            for k, (pid, tid, ts) in enumerate(zip(*columns(cu, "pid", "tid", "ts").values())):
                sp = spans.get((pid, tid))
                if sp:
                    j = bisect.bisect_right(sp[0], ts) - 1
                    if j >= 0 and ts <= sp[1][j]:
                        keep.append(k)
        if keep:
            inside = cu.take(keep)
            c = columns(inside, "name", "pid", "tid", "ts", "dur", "args.size", "args.offset")
            raw = []
            runtime = collections.defaultdict(list)
            for k in range(len(inside)):
                name, ts = c["name"][k], c["ts"][k]
                end = ts + (c["dur"][k] or 0)
                raw.append((name, c["pid"][k], c["tid"][k], ts, end, _int(c["args.size"][k]) or 0,
                            _copy_kind(name, _int(c["args.offset"][k]))))
                if name.startswith("cudaMemcpy"):
                    runtime[(c["pid"][k], c["tid"][k])].append((ts, end))
            for r in raw:
                if r[0].startswith("cuMemcpy") and any(
                        a <= r[3] and r[4] <= b for a, b in runtime.get((r[1], r[2]), ())):
                    continue
                copies.append(r)

    return Records(ops, commands, marks, copies, nested, registrations, handles, other, copies_total)


def _union(spans):
    """Merge [start, end] spans into sorted disjoint ones: (starts, ends)."""
    starts, ends = [], []
    for s, e in sorted(spans):
        if ends and s <= ends[-1]:
            ends[-1] = max(ends[-1], e)
        else:
            starts.append(s)
            ends.append(e)
    return starts, ends


def _copy_kind(name: str, kind: Optional[int]) -> str:
    if name.startswith("cudaMemcpy"):  # the runtime's cudaMemcpyKind, recorded as "offset"
        return {0: "htoh", 1: "htod", 2: "dtoh", 3: "dtod"}.get(kind, "other")
    for k in ("HtoD", "DtoH", "DtoD"):
        if k in name:
            return k.lower()
    return "other"
