#!/usr/bin/env python3
"""Check GDSight traces made with the DataCrumbs plugin build.

  check_trace.py manifest <trace.pfw.gz> <manifest.jsonl>
      Find each call gds_probe_check made in the trace and compare its recorded arguments with the
      manifest. Then report correlation: for each file I/O call, the NVMe, nvidia-fs and P2PDMA
      events carrying its corr_id. Exit 1 if any call is missing or has wrong arguments.

  check_trace.py compare <old.pfw.gz> <new.pfw.gz>
      Compare a trace from the old fork build (d1da43f) with one from the plugin build of the same
      workload: event counts and bytes per layer and event, with the old names mapped to the new
      ones, and correlation coverage. sys_io rows count only the workload's processes (those with
      cuFile or CUDA events, when the trace has any), since sys_io traces every process. Negative
      sizes (error returns) are counted as errors, not bytes. Argument names that one side has and
      the other lacks are listed. Prints the differences; it does not decide pass or fail.

Traces are DataCrumbs .pfw(.gz): one JSON event per line. Lines that do not parse are skipped.
"""
import collections
import gzip
import json
import sys

# ---- event names -------------------------------------------------------------------------------

CUFILE = {
    "cuFileRead", "cuFileWrite", "cuFileReadAsync", "cuFileWriteAsync", "cuFileBatchIOSubmit",
    "cuFileBatchIOGetStatus", "cuFileHandleRegister", "cuFileBufRegister", "cuFileBufDeregister",
}
CUDA_COPIES = {
    "cudaMemcpy", "cudaMemcpyAsync", "cudaMemcpy2D", "cudaMemcpy2DAsync", "cuMemcpy",
    "cuMemcpyAsync", "cuMemcpyAsync_ptsz", "cuMemcpyHtoD_v2", "cuMemcpyHtoDAsync_v2",
    "cuMemcpyHtoDAsync_v2_ptsz", "cuMemcpyDtoH_v2", "cuMemcpyDtoHAsync_v2",
    "cuMemcpyDtoHAsync_v2_ptsz", "cuMemcpyDtoD_v2", "cuMemcpyDtoDAsync_v2",
    "cuMemcpyDtoDAsync_v2_ptsz", "cuMemcpyBatchAsync", "cuMemcpyBatchAsync_v2",
}
NVME_ISSUE = "nvme_setup_cmd"
NVME_COMPLETE = {"nvme_complete_rq", "nvme_complete_batch_req"}
NVFS = {"nvfs_io_start_op", "nvfs_get_p2p_dma_mapping", "nvfs_mgroup_pin_shadow_pages"}
P2PDMA = {"pci_p2pdma_map_segment", "__pci_p2pdma_update_state"}
KERNEL_LAYERS = ("nvme", "nvidia-fs", "p2pdma")

# Old fork (d1da43f) name -> plugin-build name. See docs/design/datacrumbs-plugins.md, "Event names".
OLD_TO_NEW = {
    "batchentry": "cuFileBatchIOSubmit",
    "batchdone": "cuFileBatchIOGetStatus",
    "nvfs_io": "nvfs_io_start_op",
    "libc_fread": "fread",
    "libc_fwrite": "fwrite",
    "libc_preadv": "preadv",
    "libc_preadv2": "preadv2",
    "libc_pwritev": "pwritev",
    "libc_pwritev2": "pwritev2",
}


def layer_of(name, cat):
    if name in CUFILE:
        return "cufile"
    if name in CUDA_COPIES:
        return "cudamem"
    if name == NVME_ISSUE or name in NVME_COMPLETE:
        return "nvme"
    if name in NVFS or name.startswith("nvfs_"):
        return "nvidia-fs"
    if name in P2PDMA:
        return "p2pdma"
    if cat in ("sys_io", "custom1"):
        return "sys_io"
    return cat or "?"


def kind_of(name, args, old_name=None):
    """call | entry | done | issue | complete | point."""
    if old_name == "batchentry" or (name == "cuFileBatchIOSubmit" and "entry" in args):
        return "entry"
    if old_name == "batchdone" or (name == "cuFileBatchIOGetStatus" and "cookie" in args):
        return "done"
    if name == NVME_ISSUE:
        return "issue"
    if name in NVME_COMPLETE:
        return "complete"
    return "call"


def load(path):
    """Events with ph X or i, as dicts with a normalized name, layer and kind."""
    opener = gzip.open if path.endswith(".gz") else open
    events = []
    with opener(path, "rb") as f:
        for raw in f:
            line = raw.decode("utf-8", errors="replace").strip().rstrip(",")
            if not line.startswith("{"):
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("ph") not in ("X", "i", "I", "B"):
                continue
            args = e.get("args") or {}
            name = e.get("name", "")
            old = name if name in OLD_TO_NEW else None
            name = OLD_TO_NEW.get(name, name)
            if old in ("batchentry", "batchdone") and "count" in args:
                # The old fork carried each batch entry's cookie in "count" and had no entry index.
                args = dict(args)
                args["cookie"] = args.pop("count")
            if old in ("batchentry", "batchdone") and "cookie" not in args:
                args = dict(args, cookie=0)  # the old writer left zero-valued arguments out
            if name in CUDA_COPIES and "kind" not in args and "offset" in args:
                args = dict(args)  # the old fork carried a copy's cudaMemcpyKind in "offset"
                args["kind"] = args.pop("offset")
            events.append({
                "name": name,
                "cat": e.get("cat", ""),
                "layer": layer_of(name, e.get("cat", "")),
                "kind": kind_of(name, args, old),
                "pid": e.get("pid"),
                "tid": e.get("tid"),
                "ts": e.get("ts", 0),
                "dur": e.get("dur", 0),
                "args": args,
            })
    swapped = pid_tid_swapped(events)
    for e in events:
        e["process"], e["thread"] = (e["tid"], e["pid"]) if swapped else (e["pid"], e["tid"])
    print(f"{path}: pid/tid " + ("swapped (DataCrumbs before the writer fix): reading tid as the "
                                 "process" if swapped else "as written (pid = process)"))
    return events


def pid_tid_swapped(events):
    """DataCrumbs wrote the thread id as "pid" and the process id as "tid" until its writer fix
    (chrome_writer.cpp; the old fork too). A multi-threaded process shows which: written correctly,
    one pid comes with several tids; swapped, one tid comes with several pids. With no
    multi-threaded process the two read the same."""
    tids_per_pid, pids_per_tid = collections.defaultdict(set), collections.defaultdict(set)
    for e in events:
        if e["pid"] is not None and e["tid"] is not None:
            tids_per_pid[e["pid"]].add(e["tid"])
            pids_per_tid[e["tid"]].add(e["pid"])
    correct = sum(1 for v in tids_per_pid.values() if len(v) > 1)
    swapped = sum(1 for v in pids_per_tid.values() if len(v) > 1)
    return swapped > correct


def num(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


# ---- manifest check ----------------------------------------------------------------------------

FIELDS = ("size", "offset", "copy_kind", "count", "buf", "entry", "cookie")
ARG = {"copy_kind": "kind"}  # manifest field -> trace argument, where the names differ


def check_manifest(trace_path, manifest_path):
    with open(manifest_path) as f:
        lines = [json.loads(l) for l in f if l.strip()]
    pid = lines[0].get("pid")
    expected = [l for l in lines[1:] if "name" in l]
    files = [l for l in lines[1:] if "file" in l]
    events = load(trace_path)
    mine = [e for e in events if e["process"] == pid and e["layer"] in ("cufile", "cudamem")]
    print(f"trace: {len(events)} events; {len(mine)} cuFile/CUDA events from pid {pid}")

    used = set()
    failures = 0
    matched = []  # (expected, event)
    for exp in expected:
        cands = [i for i, e in enumerate(mine)
                 if i not in used and e["name"] == exp["name"] and e["kind"] == exp["kind"]]
        want = {k: exp[k] for k in FIELDS if k in exp}
        if exp["kind"] == "entry" and cands and all("entry" not in mine[i]["args"] for i in cands):
            want.pop("entry", None)  # old-fork trace: no entry index recorded
        exact = [i for i in cands
                 if all(num(mine[i]["args"].get(ARG.get(k, k))) == v for k, v in want.items())]
        label = f"{exp['name']} ({exp['kind']}) " + " ".join(f"{k}={v}" for k, v in want.items())
        if exact:
            i = exact[0]
            used.add(i)
            matched.append((exp, mine[i]))
            print(f"  ok        {label}")
            continue
        wall = exp.get("wall_ns")
        if not cands and wall is not None and wall < 1000:
            print(f"  skipped   {label}  (call took {wall} ns, under the 1 us threshold)")
            continue
        failures += 1
        if cands:
            got = {k: mine[cands[0]]["args"].get(ARG.get(k, k)) for k in want}
            extra = {k: v for k, v in mine[cands[0]]["args"].items()
                     if k not in {ARG.get(w, w) for w in want}}
            print(f"  WRONG     {label}\n            recorded {got}  other args {extra}")
        else:
            print(f"  MISSING   {label}  (wall {wall} ns)")

    leftovers = collections.Counter((mine[i]["name"], mine[i]["kind"])
                                    for i in range(len(mine)) if i not in used)
    if leftovers:
        print("  events from this pid not in the manifest (library-internal calls, or duplicates):")
        for (n, k), c in sorted(leftovers.items()):
            print(f"    {c:5d}  {n} ({k})")

    # Correlation: each file I/O call's corr_id against the kernel-side events.
    by_corr = collections.defaultdict(list)
    for e in events:
        c = num(e["args"].get("corr_id"))
        if c and e["layer"] not in ("cufile", "cudamem"):
            by_corr[c].append(e)
    print("\ncorrelation (kernel events carrying the call's corr_id):")
    cufile_corr = set()
    for exp, ev in matched:
        if not exp.get("io"):
            continue
        c = num(ev["args"].get("corr_id"))
        if exp["kind"] != "call":
            continue
        if not c:
            failures += 1
            print(f"  NO CORR_ID  {exp['name']} size={exp.get('size')}")
            continue
        cufile_corr.add(c)
        ks = by_corr.get(c, [])
        per = collections.Counter(e["name"] for e in ks)
        nvme_bytes = sum(num(e["args"].get("size")) or 0 for e in ks if e["name"] == NVME_ISSUE)
        sync = collections.Counter(num(e["args"].get("sync")) for e in ks if e["name"] == NVME_ISSUE)
        size = exp.get("size") or 0
        cover = f"{nvme_bytes / size:.2f}" if size else "-"
        # Same thread as the call: the active-op path. Other threads: the per-process path.
        same = sum(1 for e in ks if e["thread"] == ev["thread"])
        print(f"  {exp['name']:<20} size={size:<8} corr_id={c}: nvme bytes/size={cover} "
              f"sync={dict(sync)} threads same/other={same}/{len(ks) - same} events={dict(per)}")
        if exp.get("other_thread") and len(ks) - same == 0:
            failures += 1
            print("    NO OTHER-THREAD EVENTS: the per-process correlation path did not attribute "
                  "the helper thread's reads to this call")
    orphans = [c for c in by_corr if c not in cufile_corr]
    all_cufile = {num(e["args"].get("corr_id")) for e in events if e["layer"] == "cufile"}
    true_orphans = [c for c in orphans if c not in all_cufile]
    print(f"  kernel events with a corr_id matching no cuFile call in the trace: "
          f"{sum(len(by_corr[c]) for c in true_orphans)} (in {len(true_orphans)} ids)")

    if files:
        failures += check_files(trace_path, events, mine, pid, files)

    print(f"\n{'FAIL' if failures else 'PASS'}: {failures} problem(s) in {len(expected)} expected records")
    return 1 if failures else 0


def file_names(path):
    """The trace's "SH" metadata records: file hash -> path (its tail, when the path is long)."""
    opener = gzip.open if path.endswith(".gz") else open
    names = {}
    with opener(path, "rb") as f:
        for raw in f:
            line = raw.decode("utf-8", errors="replace").strip().rstrip(",")
            if '"SH"' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("ph") == "M" and e.get("name") == "SH":
                args = e.get("args") or {}
                names[num(args.get("hash"))] = args.get("value", "")
    return names


def djb2(path):
    """The file hash DataCrumbs gives a path (hash_str in its server/bpf/common.h): djb2 over the
    bytes bpf_probe_read_user_str read, the NUL included, at most 128."""
    h = 5381
    for b in (path.encode() + b"\0")[:128]:
        h = (h * 33 + (b - 256 if b > 127 else b)) & 0xFFFFFFFF
    return h


def check_files(trace_path, events, mine, pid, files):
    """Which file each cuFile call used, and file paths. cuFileHandleRegister records the handle
    and the device and inode of the file it registers; each cuFile I/O call and batch entry the
    handle it used; the program's sys_io calls on the file carry a hash that an "SH" record
    resolves to its path; and every SH record's path hashes to its hash."""
    failures = 0
    want = files[0]
    print(f"\nfiles: {want['file']} dev={want['dev']} ino={want['ino']} fh={want['fh']}")
    regs = [e for e in mine if e["name"] == "cuFileHandleRegister"]
    got = [{k: num(e["args"].get(k)) for k in ("fh", "dev", "ino")} for e in regs]
    if any(g == {k: want[k] for k in ("fh", "dev", "ino")} for g in got):
        print("  ok        cuFileHandleRegister fh, dev and ino")
    else:
        failures += 1
        print(f"  WRONG     cuFileHandleRegister recorded {got}")
    io = [e for e in mine if e["name"] in ("cuFileRead", "cuFileWrite", "cuFileReadAsync",
                                           "cuFileWriteAsync") or e["kind"] == "entry"]
    wrong = collections.Counter(e["name"] + (" entry" if e["kind"] == "entry" else "")
                                for e in io if num(e["args"].get("fh")) != want["fh"])
    if io and not wrong:
        print(f"  ok        fh on all {len(io)} cuFile I/O calls and batch entries")
    else:
        failures += 1
        print(f"  WRONG     fh missing or different on {dict(wrong) or 'all (no I/O calls)'}")
    names = file_names(trace_path)
    # A path the probe could not read (bpf_probe_read_user_str failed: the page was not resident)
    # is hashed as 128 zero bytes and written as "": unknown, not wrong.
    unreadable = djb2("\0" * 127)
    wrong = [v for h, v in names.items() if djb2(v) != h and (v, h) != ("", unreadable)]
    if names and not wrong:
        n = sum(1 for h, v in names.items() if (v, h) == ("", unreadable))
        print(f"  ok        all {len(names)} SH records: each path hashes to its hash "
              f"({n} unreadable, written as \"\")")
    else:
        failures += 1
        print(f"  WRONG     {len(wrong)} of {len(names)} SH records: the path does not hash to "
              f"the hash (read from the wrong place), e.g. {wrong[:3]}")
    base = want["file"].rsplit("/", 1)[-1]
    hashes = {num(e["args"].get("fhash")) for e in events
              if e["process"] == pid and e["layer"] == "sys_io" and e["args"].get("fhash")}
    resolved = sorted({names[h] for h in hashes if h in names})
    print(f"  SH records: {len(names)}; this program's sys_io calls name {len(hashes)} file "
          f"hashes, {sum(1 for h in hashes if h in names)} resolved")
    if want["file"] in resolved:
        print(f"  ok        the data file's path is in the trace ({want['file']})")
    else:
        failures += 1
        near = [p for p in resolved if p.endswith(base)] or resolved[:5]
        print(f"  MISSING   the data file's path ({want['file']}); resolved: {near}")
    return failures


# ---- old vs new ---------------------------------------------------------------------------------

def signed(v):
    v = num(v)
    if v is not None and v >= 1 << 63:
        v -= 1 << 64
    return v


def workload_processes(events):
    return {e["process"] for e in events if e["layer"] in ("cufile", "cudamem")}


def summarize(events, procs=None):
    # (layer, name, kind) -> [count, bytes, errors]; sys_io limited to procs when given
    rows = collections.defaultdict(lambda: [0, 0, 0])
    for e in events:
        if e["layer"] == "sys_io":
            if e["cat"] not in ("sys_io", "custom1"):
                continue
            if procs and e["process"] not in procs:
                continue
        k = (e["layer"], e["name"], e["kind"])
        rows[k][0] += 1
        size = signed(e["args"].get("size")) or 0
        if size < 0:
            rows[k][2] += 1
        else:
            rows[k][1] += size
    return rows


def arg_names(events):
    names = collections.defaultdict(set)
    for e in events:
        names[(e["layer"], e["name"], e["kind"])].update(e["args"])
    return names


def corr_stats(events):
    cufile_ids = {num(e["args"].get("corr_id")) for e in events if e["layer"] == "cufile"} - {None, 0}
    out = {}
    for layer in KERNEL_LAYERS:
        ks = [e for e in events if e["layer"] == layer and e["kind"] != "complete"]
        if not ks:
            continue
        with_id = [e for e in ks if num(e["args"].get("corr_id"))]
        linked = [e for e in with_id if num(e["args"].get("corr_id")) in cufile_ids]
        out[layer] = (len(ks), len(with_id), len(linked))
    return out


def compare(old_path, new_path):
    old, new = load(old_path), load(new_path)
    pa, pb = workload_processes(old), workload_processes(new)
    print(f"workload processes (with cuFile/CUDA events): old {sorted(pa)}  new {sorted(pb)}"
          + ("" if pa and pb else "  -> sys_io rows cover every process"))
    a, b = summarize(old, pa if pa and pb else None), summarize(new, pb if pa and pb else None)
    # Old traces name both NVMe completion paths nvme_complete_rq.
    for rows in (a, b):
        for k in [k for k in rows if k[1] == "nvme_complete_batch_req"]:
            tgt = (k[0], "nvme_complete_rq", k[2])
            for i in range(3):
                rows[tgt][i] += rows[k][i]
            del rows[k]
    keys = sorted(set(a) | set(b))
    print(f"{'layer':<10} {'event':<28} {'kind':<9} {'old n':>8} {'new n':>8} {'old bytes':>14} "
          f"{'new bytes':>14} {'old err':>7} {'new err':>7}")
    for k in keys:
        if k[0] not in ("cufile", "cudamem", "nvme", "nvidia-fs", "p2pdma", "sys_io"):
            continue
        oa, ob = a.get(k, [0, 0, 0]), b.get(k, [0, 0, 0])
        flag = "" if oa == ob else "  <-"
        print(f"{k[0]:<10} {k[1]:<28} {k[2]:<9} {oa[0]:>8} {ob[0]:>8} {oa[1]:>14} {ob[1]:>14} "
              f"{oa[2]:>7} {ob[2]:>7}{flag}")
    na, nb = arg_names(old), arg_names(new)
    diffs = [(k, sorted(na[k] - nb[k]), sorted(nb[k] - na[k])) for k in keys if k in na and k in nb]
    diffs = [d for d in diffs if d[1] or d[2]]
    print("\nargument names (events on both sides): " + ("identical" if not diffs else ""))
    for k, only_old, only_new in diffs:
        print(f"  {k[0]:<10} {k[1]:<28} {k[2]:<9} only old {only_old}  only new {only_new}")
    print("\ncorrelation: events / with corr_id / linked to a cuFile call in the same trace")
    ca, cb = corr_stats(old), corr_stats(new)
    for layer in KERNEL_LAYERS:
        if layer in ca or layer in cb:
            print(f"  {layer:<10} old {ca.get(layer, (0, 0, 0))}  new {cb.get(layer, (0, 0, 0))}")
    return 0


def main(argv):
    if len(argv) == 4 and argv[1] == "manifest":
        return check_manifest(argv[2], argv[3])
    if len(argv) == 4 and argv[1] == "compare":
        return compare(argv[2], argv[3])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
