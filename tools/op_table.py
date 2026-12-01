#!/usr/bin/env python3
"""op_table.py — per-operation table for one traced run, on either GDS transport.

Builds one row per application read and attributes the device work to it:

  operations   cuFileRead / cuFileReadAsync / batch entries (cuFile plugin, with offset, size, corr_id),
               and reads recorded with offset and buffer (sys_io's pread64/preadv/preadv2 on a data file; the libc
               pread / libc_preadv* probes in older traces) that are NOT nested inside a cuFileRead.
               A pread nested inside a cuFileRead (same thread, or a cuFile worker thread reading inside
               the op's 4 KiB-rounded range while it is in flight) is part of that cuFile call (on the PCI P2PDMA
               transport cuFile issues its direct read as an O_DIRECT pread into GPU memory; with a host
               buffer it reads into host memory); it is counted as a child of the cuFile op, never as a
               separate POSIX op.
  P2P mappings pci_p2pdma_map_segment and nvfs_get_p2p_dma_mapping events, joined to their cuFile op by
               corr_id. A cuFile op with >= 1 mapping is direct; one with none is host-staged.
  registration cuFileBufRegister ranges (cuFile plugin with buffer capture). A direct op whose buffer is
               outside every registered range is staged: cuFile reads into its own internal buffer and
               copies to the application's after. The nested preads of staged ops reuse a few
               addresses; those of registered ops advance with the application's buffer.
  NVMe commands nvme_setup_cmd, attributed address first: sector -> FIEMAP of the data file(s) -> the op
               whose byte range contains it. When several ops cover it, the corr_id breaks the tie only
               if the command was issued on the op's own thread (sync=1). Commands outside the data files
               are reported as 'other files'.

  setup        cuFileHandleRegister (the first one opens the cuFile driver), cuFileBufRegister and
               cuFileBufDeregister: count, total and longest call.
  device       from nvme_complete_rq (issue to completion, tracer with izzet/datacrumbs#6): busy time (union of
               the commands in flight), span, busy share, latency percentiles, mean and peak commands in flight.
  timeline     with --timeline MS: MiB the drive was asked for per MS-millisecond bin, from the first command.

Usage: op_table.py TRACE --file DATAFILE [--file DATAFILE ...] [--csv OPS.csv] [--json SUMMARY.json] [--timeline MS]
Needs filefrag (e2fsprogs) on the node that holds the files. Standard library only.
"""
from __future__ import annotations

import argparse, bisect, collections, csv, gzip, json, re, subprocess, sys

SEC, BS, GRID = 512, 4096, 4096
EXT_RE = re.compile(r'^\s*\d+:\s+(\d+)\.\.\s+\d+:\s+(\d+)\.\.\s+\d+:\s+(\d+):')
CUFILE_OPS = ("cuFileRead", "cuFileReadAsync", "batchentry")
P2P_EVENTS = ("pci_p2pdma_map_segment", "__pci_p2pdma_update_state", "nvfs_get_p2p_dma_mapping")  # 2nd: kernels 6.17+


POSIX_READS = {"pread", "libc_preadv", "libc_preadv2"}  # cuFile plugin's libc probes (traces before datacrumbs#9)
SYS_READS = {"pread64", "preadv", "preadv2"}  # sys_io's system calls, recorded with offset and buffer since #9


def data_file_hashes(ev, files):
    """File hashes whose path record names one of the data files (paths may be stored truncated: match a suffix)."""
    out = set()
    for e in ev:
        if e.get("name") == "SH":
            v = e.get("args", {}).get("value") or ""
            if v and any(f == v or f.endswith(v) for f in files):
                out.add(e["args"].get("hash"))
    return out


def posix_read(e, data_hashes):
    """A read recorded with its file offset and buffer: a libc probe event (older traces), or a sys_io system call
    on a data file (one record per call, since datacrumbs#9). fread has no file offset, so it is not attributed."""
    if e.get("cat") == "cufile":
        return e.get("name") in POSIX_READS
    if e.get("cat") == "custom1" and e.get("name") in SYS_READS:
        g = e.get("args", {})
        return "offset" in g and g.get("fhash") in data_hashes
    return False


def req_size(g):
    """Bytes requested: sys_io's req (its size is what the call returned), else the libc probe's size."""
    return int(g.get("req", g.get("size", 0)))

def thread_of(e):
    """Thread id of an event. DataCrumbs' Chrome writer stores bpf_get_current_pid_tgid() as
    pid = low 32 bits (the thread id) and tid = high 32 bits (the process id), so the thread is "pid"."""
    return e.get("pid")


def load(path):
    ev = []
    with gzip.open(path, "rt", errors="replace") as f:
        for ln in f:
            ln = ln.strip().rstrip(",")
            if not ln or ln[0] != "{":
                continue
            try:
                ev.append(json.loads(ln))
            except ValueError:
                pass
    return ev


def extents(files):
    """[(physical_block, logical_block, length_blocks, file_index)] sorted by physical block."""
    out = []
    for i, fp in enumerate(files):
        txt = subprocess.run(["filefrag", "-v", fp], capture_output=True, text=True).stdout
        for m in (EXT_RE.match(l) for l in txt.splitlines()):
            if m:
                out.append((int(m.group(2)), int(m.group(1)), int(m.group(3)), i))
    out.sort()
    return out


def pct(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("trace")
    ap.add_argument("--file", action="append", required=True, help="data file the workload reads")
    ap.add_argument("--csv", help="write one row per op")
    ap.add_argument("--json", help="write the summary as JSON")
    ap.add_argument("--timeline", type=float, metavar="MS", help="add MiB issued to the drive per MS-millisecond bin")
    a = ap.parse_args()

    ev = load(a.trace)
    ext = extents(a.file)
    ext_start = [e[0] for e in ext]

    def to_file(sector):
        pb = sector * SEC // BS
        i = bisect.bisect_right(ext_start, pb) - 1
        if i < 0:
            return None
        ps, ls, ln, fi = ext[i]
        if pb >= ps + ln:
            return None
        return fi, (ls + pb - ps) * BS + (sector * SEC) % BS

    # --- operations -----------------------------------------------------------------------------
    ops = []
    win = collections.defaultdict(list)          # tid -> [(start, end, op index)] of sync cuFileRead
    for e in ev:
        n, g = e.get("name"), e.get("args", {})
        if n in CUFILE_OPS and g.get("size"):
            op = dict(kind="cuFile", api=n, tid=thread_of(e), ts=e["ts"], dur=e.get("dur", 0),
                      offset=int(g.get("offset", 0)), size=int(g["size"]), corr_id=g.get("corr_id"),
                      buf=g.get("buf"), registered=None,
                      p2p=0, nested_preads=0, cmds=0, dev_bytes=0)
            ops.append(op)
            if n == "cuFileRead":
                win[op["tid"]].append((op["ts"], op["ts"] + op["dur"], len(ops) - 1))
    for w in win.values():
        w.sort()
    nested = cross_thread = 0
    child_bufs = collections.defaultdict(set)
    all_win = sorted(w for ws in win.values() for w in ws)
    data_hashes = data_file_hashes(ev, a.file)
    for e in ev:
        # reads recorded with offset, size and buffer: sys_io system calls on a data file, or the libc probes
        if not posix_read(e, data_hashes):
            continue
        g = e.get("args", {})
        if not g.get("size"):
            continue
        parent = None
        for s, en, i in win.get(thread_of(e), ()):
            if s <= e["ts"] <= en:
                parent = i
                break
        if parent is None:
            # cuFile splits a large read across its worker threads (execution.max_request_parallelism),
            # so a nested pread can run on another thread: take the cuFileRead in flight whose byte
            # range, rounded out to 4 KiB, contains the pread's range.
            po, pe = int(g.get("offset", 0)), int(g.get("offset", 0)) + req_size(g)
            for s, en, i in all_win:
                if s > e["ts"]:
                    break
                if en >= e["ts"]:
                    o = ops[i]
                    lo = o["offset"] - o["offset"] % GRID
                    hi = o["offset"] + o["size"] + (-(o["offset"] + o["size"])) % GRID
                    if lo <= po and pe <= hi:
                        parent = i
                        cross_thread += 1
                        break
        if parent is not None:
            ops[parent]["nested_preads"] += 1
            nested += 1
            if g.get("buf") is not None:
                child_bufs[parent].add(g["buf"])
        else:
            ops.append(dict(kind="POSIX", api=e["name"], tid=thread_of(e), ts=e["ts"], dur=e.get("dur", 0),
                            offset=int(g.get("offset", 0)), size=req_size(g), corr_id=None,
                            buf=g.get("buf"), registered=None,
                            p2p=0, nested_preads=0, cmds=0, dev_bytes=0))

    # registered ranges (only present when the tracer captures cuFileBufRegister)
    regs = [(int(e["args"]["buf"]), int(e["args"].get("size", 0))) for e in ev
            if e.get("name") == "cuFileBufRegister" and e.get("args", {}).get("buf")]
    have_buf = any(op["buf"] is not None for op in ops if op["kind"] == "cuFile")
    if have_buf:
        for op in ops:
            if op["kind"] == "cuFile" and op["buf"] is not None:
                b = int(op["buf"])
                op["registered"] = any(r <= b and b + op["size"] <= r + n for r, n in regs)

    # Ops sharing a corr_id: the entries of one cuFileBatchIOSubmit all carry the submit's corr_id. Their P2P
    # mappings are spread over the entries in order; the corr_id time key is used only when it names one op.
    group = collections.defaultdict(list)
    for i, op in enumerate(ops):
        if op["corr_id"] is not None:
            group[op["corr_id"]].append(i)
    by_corr = {c: g[0] for c, g in group.items() if len(g) == 1}

    # A mapping without a usable corr_id (cuFile's batch I/O runs on its worker threads, where the tracer has
    # no corr_id) is linked below through the NVMe command it precedes on the same thread.
    orphan_p2p = collections.defaultdict(list)    # tid -> sorted mapping timestamps
    p2p_seen = collections.Counter()
    for e in ev:
        if e.get("name") in P2P_EVENTS:
            c = (e.get("args") or {}).get("corr_id")
            g = group.get(c)
            if not g:
                orphan_p2p[thread_of(e)].append(e["ts"])
            else:
                ops[g[p2p_seen[c] % len(g)]]["p2p"] += 1
                p2p_seen[c] += 1

    # --- NVMe commands, address first -------------------------------------------------------------
    order = sorted(range(len(ops)), key=lambda i: ops[i]["offset"])
    starts = [ops[i]["offset"] for i in order]
    maxsize = max((op["size"] for op in ops), default=0)

    def covering(lo, hi):
        """(ops containing the command's first byte, all ops overlapping its range)."""
        point, overlap = [], []
        j = bisect.bisect_right(starts, hi) - 1
        while j >= 0 and starts[j] >= lo - maxsize:
            op = ops[order[j]]
            if op["offset"] < hi and op["offset"] + op["size"] > lo:
                overlap.append(order[j])
                if op["offset"] <= lo:
                    point.append(order[j])
            j -= 1
        if len(overlap) > 1:
            stat["cmd_spans_ops"] += 1
        return point, overlap

    for v in orphan_p2p.values():
        v.sort()
    orphan_used = collections.defaultdict(set)
    P2P_AFTER_US, P2P_BEFORE_US = 200, 50   # on the P2PDMA path the mapping follows its command by ~5 us

    def take_orphan_p2p(tid, ts):
        v = orphan_p2p.get(tid)
        if not v:
            return False
        j = bisect.bisect_left(v, ts)
        k = j
        while k < len(v) and v[k] - ts <= P2P_AFTER_US:
            if k not in orphan_used[tid]:
                orphan_used[tid].add(k); return True
            k += 1
        k = j - 1
        while k >= 0 and ts - v[k] <= P2P_BEFORE_US:
            if k not in orphan_used[tid]:
                orphan_used[tid].add(k); return True
            k -= 1
        return False

    multi_file = len(a.file) > 1
    stat = collections.Counter()
    cmd_sizes = collections.defaultdict(collections.Counter)
    for e in ev:
        if e.get("name") != "nvme_setup_cmd":
            continue
        g = e.get("args", {})
        if int(g.get("op", 0)) != 0:             # reads only
            continue
        sec, size = int(g.get("sector", 0)), int(g.get("size", 0))
        loc = to_file(sec)
        if loc is None:
            stat["cmd_other_files"] += 1
            continue
        _, foff = loc
        point, hits = covering(foff, foff + max(size, 1))
        cid, sync = g.get("corr_id"), int(g.get("sync", 0))
        timed = by_corr.get(cid) if sync else None   # the time key, only when it is valid
        pick = None
        if timed is not None and timed in hits:
            pick = timed; stat["cmd_by_address+time"] += 1
        elif len(hits) == 1 and not multi_file:
            pick = hits[0]; stat["cmd_by_address"] += 1
        elif len(point) == 1 and not multi_file:
            pick = point[0]; stat["cmd_by_address_first_byte"] += 1
        elif not hits and timed is not None and not multi_file:
            pick = timed; stat["cmd_by_time_only"] += 1   # e.g. readahead beyond the op
        elif hits:
            stat["cmd_ambiguous"] += 1
        else:
            stat["cmd_unattributed"] += 1
        if pick is not None:
            if take_orphan_p2p(thread_of(e), e["ts"]):
                ops[pick]["p2p"] += 1; stat["p2p_linked_by_cmd"] += 1
            ops[pick]["cmds"] += 1
            ops[pick]["dev_bytes"] += size
            cmd_sizes[cls_of(ops[pick])][size] += 1

    # --- summary ------------------------------------------------------------------------------------
    classes = collections.OrderedDict()
    for i, op in enumerate(ops):
        c = cls_of(op)
        if op["kind"] == "POSIX" and op["cmds"] == 0:
            continue                              # a pread of some other file (no device work in the data file)
        s = classes.setdefault(c, dict(ops=0, req_bytes=0, dev_bytes=0, cmds=0, aligned_off=0, aligned_size=0,
                                       threads=set(), sizes=collections.Counter(), durs=[], nested=0,
                                       child_bufs=set()))
        s["ops"] += 1; s["req_bytes"] += op["size"]; s["dev_bytes"] += op["dev_bytes"]; s["cmds"] += op["cmds"]
        s["aligned_off"] += op["offset"] % GRID == 0; s["aligned_size"] += op["size"] % GRID == 0
        s["threads"].add(op["tid"]); s["sizes"][op["size"]] += 1; s["durs"].append(op["dur"])
        s["nested"] += op["nested_preads"]; s["child_bufs"] |= child_bufs.get(i, set())
    summary = dict(trace=a.trace, files=a.file, nested_preads=nested, nested_cross_thread=cross_thread,
                   p2p_without_op=sum(len(v) - len(orphan_used[t]) for t, v in orphan_p2p.items()),
                   registered_ranges=[(hex(r), n) for r, n in regs], buffers_traced=have_buf,
                   commands=dict(stat), classes={})
    tot_req = sum(s["req_bytes"] for s in classes.values()) or 1
    for c, s in classes.items():
        summary["classes"][c] = dict(
            ops=s["ops"], req_MiB=round(s["req_bytes"] / 2**20, 2), share_of_bytes=round(s["req_bytes"] / tot_req, 4),
            dev_MiB=round(s["dev_bytes"] / 2**20, 2),
            dev_over_req=round(s["dev_bytes"] / s["req_bytes"], 3) if s["req_bytes"] else None,
            cmds=s["cmds"], offset_4k_aligned=s["aligned_off"], size_4k_multiple=s["aligned_size"],
            threads=len(s["threads"]), top_sizes=s["sizes"].most_common(4),
            dur_us_p50=pct(s["durs"], 50), dur_us_p99=pct(s["durs"], 99),
            cmd_sizes=cmd_sizes[c].most_common(4),
            nested_preads=s["nested"], nested_distinct_bufs=len(s["child_bufs"]))
    summary["setup"] = setup_costs(ev)
    summary["device"] = device_busy(ev)
    if a.timeline:
        summary["timeline_MiB_per_bin"] = dict(bin_ms=a.timeline, MiB=timeline(ev, a.timeline))
    print(json.dumps(summary, indent=1, default=str))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(summary, f, indent=1, default=str)
    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["cls"] + list(ops[0].keys()) if ops else ["cls"])
            w.writeheader()
            for op in ops:
                w.writerow(dict(cls=cls_of(op), **op))


def setup_costs(ev):
    """One-time costs: handle registration (the first opens the cuFile driver) and buffer (de)registration."""
    out = {}
    for name in ("cuFileHandleRegister", "cuFileBufRegister", "cuFileBufDeregister"):
        d = [e.get("dur", 0) for e in ev if e.get("name") == name and e.get("cat") == "cufile"]
        if d:
            out[name] = dict(calls=len(d), total_ms=round(sum(d) / 1e3, 3), longest_ms=round(max(d) / 1e3, 3))
    return out


def device_busy(ev):
    """Drive busy time and queue depth from NVMe completions (issue to completion per command)."""
    iv = sorted((e["ts"], e["ts"] + e.get("dur", 0)) for e in ev if e.get("name") == "nvme_complete_rq")
    if not iv:
        n = sum(1 for e in ev if e.get("name") == "nvme_setup_cmd")
        return dict(completions=0, commands_issued=n,
                    note="no NVMe completions in the trace (they need the tracer from izzet/datacrumbs#6)")
    busy, (s0, e0) = 0, iv[0]
    for a, b in iv[1:]:
        if a > e0:
            busy += e0 - s0
            s0, e0 = a, b
        else:
            e0 = max(e0, b)
    busy += e0 - s0
    span = max(b for _, b in iv) - iv[0][0]
    edges = sorted([(a, 1) for a, _ in iv] + [(b, -1) for _, b in iv])
    depth = peak = 0
    for _, d in edges:
        depth += d
        peak = max(peak, depth)
    lat = [b - a for a, b in iv]
    return dict(completions=len(iv), busy_ms=round(busy / 1e3, 3), span_ms=round(span / 1e3, 3),
                busy_share=round(busy / span, 4) if span else None,
                latency_us_p50=pct(lat, 50), latency_us_p99=pct(lat, 99),
                inflight_mean=round(sum(lat) / span, 2) if span else None, inflight_peak=peak)


def timeline(ev, bin_ms):
    """MiB issued to the drive per bin, from the first NVMe command."""
    cmds = sorted((e["ts"], int(e.get("args", {}).get("size", 0))) for e in ev if e.get("name") == "nvme_setup_cmd")
    if not cmds:
        return []
    t0, w = cmds[0][0], bin_ms * 1e3
    bins = collections.Counter()
    for t, size in cmds:
        bins[int((t - t0) // w)] += size
    return [round(bins.get(i, 0) / 2**20, 2) for i in range(max(bins) + 1)]


def cls_of(op):
    if op["kind"] == "POSIX":
        return "POSIX (no cuFile)"
    if not op["p2p"]:
        return "cuFile host-staged"
    if op["registered"] is None:
        return "cuFile direct"
    return "cuFile direct, registered" if op["registered"] else "cuFile direct, staged (unregistered buffer)"


if __name__ == "__main__":
    sys.exit(main())
