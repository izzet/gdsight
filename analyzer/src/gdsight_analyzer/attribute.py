"""Attribute each NVMe command, kernel-route marker and CUDA copy to an operation; set each
operation's route.

A command goes to one operation, trying in turn (the paper's composition order,
tools/compose_score.py, without the address basis, which needs extent maps):
  corr_id  the command's corr_id names an operation and its sync bit says the id is valid;
  thread   the operation open on the command's thread when it was issued;
  sole     the only operation of the command's process in flight then.
A command none of them places is counted by reason: another process (one with no operations),
no operation in flight, or several in flight.

The routes follow GIOmeter's (src/ops.cpp), from the evidence a GDSight trace has.
"""

from __future__ import annotations

import collections
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .load import Trace
from .ops import GPU_MAPPED, HOST_BOUNCE, OpIndex, Records, build

BASES = ("address", "corr_id", "thread", "sole")
REASONS = ("another process", "no operation in flight", "several in flight")


@dataclass
class Result:
    trace: Trace
    records: Records
    attributed: collections.Counter = field(default_factory=collections.Counter)  # basis -> commands
    unattributed: collections.Counter = field(default_factory=collections.Counter)  # reason -> commands
    unattributed_pids: Dict[int, int] = field(default_factory=dict)
    copies_unattributed: int = 0
    seconds: float = 0.0

    @property
    def ops(self):
        return self.records.ops


def analyze(trace: Trace) -> Result:
    start = time.monotonic()
    rec = build(trace)
    res = Result(trace, rec)
    ops = rec.ops
    idx = OpIndex(ops)
    # The entries of one batch (one cuFileBatchIOSubmit call) count as one operation for the
    # corr_id and time bases: they share its corr_id and are in flight together, so only
    # addresses can tell them apart. A command placed in a batch goes to its first entry.
    unit = {}
    for i, o in enumerate(ops):
        unit[i] = unit.setdefault(("batch", o.pid, o.corr), i) if o.entry and o.corr else i

    def claim(pid: int, tid: int, t: int, corr: Optional[int], use_corr: bool):
        if use_corr and corr:
            hit = idx.by_corr.get(corr)
            if hit:
                return unit[hit[0]], "corr_id"
        i = idx.on_thread(pid, tid, t)
        if i >= 0:
            return unit[i], "thread"
        flight = {unit[i] for i in idx.in_flight(pid, t)}
        if len(flight) == 1:
            return flight.pop(), "sole"
        if not idx.has_process(pid):
            return -1, "another process"
        return -1, "no operation in flight" if not flight else "several in flight"

    for c in rec.commands:
        i, how = claim(c.pid, c.tid, c.ts, c.corr, bool(c.sync))
        if i < 0:
            res.unattributed[how] += 1
            res.unattributed_pids[c.pid] = res.unattributed_pids.get(c.pid, 0) + 1
            continue
        o = ops[i]
        o.cmds += 1
        o.dev_bytes += c.size
        o.basis[how] += 1
        res.attributed[how] += 1

    for name, pid, tid, ts, corr in rec.marks:
        hit = idx.by_corr.get(corr) if corr else None
        i = unit[hit[0]] if hit else claim(pid, tid, ts, None, False)[0]
        if i < 0:
            continue
        if name in GPU_MAPPED:
            ops[i].gpu_mapped += 1
        elif name in HOST_BOUNCE:
            ops[i].host_bounce += 1

    res.copies_unattributed = rec.copies_total - len(rec.copies)
    for name, pid, tid, s, e, size, kind in rec.copies:
        i = idx.on_thread(pid, tid, s, "cufile")
        if i < 0:
            res.copies_unattributed += 1
            continue
        o = ops[i]
        if kind == "dtod":
            o.copies_dtod += 1
        elif kind == "htod":
            o.copies_htod += 1
        else:
            o.copies_other += 1
        o.copy_bytes += size

    # The buffer a cuFile call's reads may land in: the registered range holding its buffer, else
    # the buffer and the call's size.
    extent = {}
    for i, o in enumerate(ops):
        if o.layer != "cufile" or not o.buf:
            continue
        extent[i] = (o.buf, o.buf + max(o.size, 1))
        for pid, ts, buf, size in rec.registrations:
            if pid == o.pid and ts <= o.start and buf <= o.buf < buf + size:
                o.registered = True
                extent[i] = (buf, buf + size)
                break
    for i, tid, ts, buf, size in rec.nested:
        o = ops[i]
        o.nested_reads += 1
        if buf is not None:
            o.nested_with_buffer += 1
            if i in extent and extent[i][0] <= buf < extent[i][1]:
                o.nested_into_buffer += 1

    # Every host config with the cuFile probes has a kernel-route probe too (nvidia-fs or P2PDMA),
    # so with cuFile calls in the trace, no mapping events means none happened.
    mapped_recorded = bool(rec.marks) or "cufile" in trace.categories
    # A batch's route evidence was counted on its first entry: every entry of it shares it.
    for i, o in enumerate(ops):
        if unit[i] != i:
            first = ops[unit[i]]
            first.nested_reads += o.nested_reads
            first.nested_with_buffer += o.nested_with_buffer
            first.nested_into_buffer += o.nested_into_buffer
    for i, o in enumerate(ops):
        route(ops[unit[i]] if unit[i] != i else o, mapped_recorded, "cudamem" in trace.categories)
        if unit[i] != i:
            o.route, o.route_basis = ops[unit[i]].route, ops[unit[i]].route_basis
    res.seconds = time.monotonic() - start
    return res


def route(o, mapped_recorded: bool, copies_recorded: bool) -> None:
    if o.layer == "posix":
        o.route, o.route_basis = "posix", "a POSIX call outside any cuFile call"
    elif o.host_bounce and not o.gpu_mapped:
        o.route, o.route_basis = "host_staged", "nvidia-fs staged it through host pages"
    elif o.gpu_mapped:
        if o.copies_dtod and (o.size == 0 or o.copy_bytes * 2 >= o.size):
            o.route = "direct_staged"
            o.route_basis = "GPU memory mapped, then device-to-device copies to the application's buffer"
        elif o.nested_with_buffer and o.nested_into_buffer * 2 < o.nested_with_buffer and o.buf:
            o.route, o.route_basis = "direct_staged", "cuFile's reads target its own buffer, not the application's"
        else:
            o.route = "direct"
            o.route_basis = ("cuFile's reads target the application's buffer" if o.nested_into_buffer
                             else "GPU memory mapped, no staging copy" if copies_recorded
                             else "GPU memory mapped (staging copies not recorded)")
    elif mapped_recorded and o.nested_reads:
        o.route, o.route_basis = "host_staged", "no GPU memory mapping; cuFile read into host memory"
    elif o.copies_htod:
        o.route, o.route_basis = "host_staged", "host-to-device copies and no GPU memory mapping"
    else:
        o.route, o.route_basis = "unknown", "no route evidence in the trace"
