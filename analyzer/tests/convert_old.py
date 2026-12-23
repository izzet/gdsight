#!/usr/bin/env python3
"""Convert a trace from before the DataCrumbs plugin build into the plugin build's form, so the
analyzer's tests can use the paper's stored traces. Not installed: gdsight-analyze reads traces
from tracer/ builds only.

  convert_old.py [--ids swap|keep] OLD.pfw.gz NEW.pfw.gz

What changes (docs/design/datacrumbs-plugins.md, "Event names"):
  - category custom1 (system calls) becomes sys_io; libc_X becomes X, in sys_io;
  - nvfs_io becomes nvfs_io_start_op;
  - batchentry becomes cuFileBatchIOSubmit with args entry (its index among the entries of the
    same submission) and cookie (the old "count"); batchdone becomes cuFileBatchIOGetStatus with
    arg cookie (the old "count", 0 when absent);
  - CUDA copies (cudaMemcpy*, cuMemcpy*) move from category cufile to cudamem, their
    direction from offset to kind; NVMe commands move from block to nvme;
  - the old cuFile plugin's own libc probes (pread, pwrite in category cufile) are dropped: the
    plugin build has none, and sys_io records the same calls as system calls. Their offset and
    buffer go to the pread64 or pwrite64 system call each one wraps (same thread, within its
    time), which in the plugin build records them itself;
  - with --ids swap (the default), pid and tid trade places: old writers had them swapped.
What cannot change: other old system calls carry no offset, buffer or requested size, and the old
file-name records are partly wrong (25-33% in the paper's traces).
"""
import argparse
import bisect
import collections
import gzip
import json
import sys


LIBC_CALLS = {"pread": "pread64", "pwrite": "pwrite64"}  # the old libc probe: the system call it makes


def records(src):
    opener = gzip.open if src.endswith(".gz") else open
    with opener(src, "rb") as f:
        for raw in f:
            line = raw.decode("utf-8", "replace").strip().rstrip(",")
            if not line.startswith("{"):
                continue
            try:
                yield json.loads(line)
            except ValueError:
                continue


def libc_calls(src, swap):
    """The old libc probes' calls, by (pid, tid, system call name): their start times, sorted, and
    the calls (start, end, args) in that order."""
    calls = collections.defaultdict(list)
    for e in records(src):
        if e.get("cat") == "cufile" and e.get("name") in LIBC_CALLS and e.get("ph") != "M":
            pid, tid = (e.get("tid"), e.get("pid")) if swap else (e.get("pid"), e.get("tid"))
            ts = e.get("ts", 0)
            calls[(pid, tid, LIBC_CALLS[e["name"]])].append((ts, ts + e.get("dur", 0), e.get("args") or {}))
    for k, v in calls.items():
        v.sort(key=lambda c: c[0])
        calls[k] = ([c[0] for c in v], v)
    return calls


def wrapping(calls, e):
    """The libc call on the system call's thread whose time contains it, or None."""
    found = calls.get((e.get("pid"), e.get("tid"), e.get("name")))
    if not found:
        return None
    starts, v = found
    ts = e.get("ts", 0)
    end = ts + e.get("dur", 0)
    i = bisect.bisect_right(starts, ts)
    for start, stop, args in reversed(v[max(0, i - 4):i]):
        if start <= ts and end <= stop:
            return args
    return None


def convert(src, dst, swap=True):
    entries = collections.Counter()
    calls = libc_calls(src, swap)
    n_in = n_out = 0
    with gzip.open(dst, "wt") as out:
        out.write("[\n")
        for e in records(src):
            n_in += 1
            name, cat = e.get("name", ""), e.get("cat", "")
            args = e.get("args") or {}
            if e.get("ph") != "M":
                if swap and "pid" in e and "tid" in e:
                    e["pid"], e["tid"] = e["tid"], e["pid"]
                if cat == "custom1":
                    e["cat"] = "sys_io"
                    if name in LIBC_CALLS.values() and "offset" not in args:
                        libc = wrapping(calls, e)
                        if libc is not None:
                            args = dict(args)
                            for k in ("offset", "buf"):
                                if k in libc:
                                    args[k] = libc[k]
                            e["args"] = args
                if name.startswith("libc_"):
                    e["name"], e["cat"] = name[len("libc_"):], "sys_io"
                elif name == "nvfs_io":
                    e["name"] = "nvfs_io_start_op"
                elif name == "batchentry":
                    key = (e.get("pid"), e.get("tid"), e.get("ts"))
                    args = dict(args)
                    args["cookie"] = args.pop("count", 0)
                    args["entry"] = entries[key]
                    entries[key] += 1
                    e["name"], e["args"] = "cuFileBatchIOSubmit", args
                elif name == "batchdone":
                    args = dict(args)
                    args["cookie"] = args.pop("count", 0)
                    e["name"], e["args"] = "cuFileBatchIOGetStatus", args
                elif cat == "cufile" and (name.startswith("cudaMemcpy") or name.startswith("cuMemcpy")):
                    e["cat"] = "cudamem"
                    if "offset" in args:
                        args = dict(args)
                        args["kind"] = args.pop("offset")
                        e["args"] = args
                elif cat == "block":
                    e["cat"] = "nvme"
                elif cat == "cufile" and name in ("pread", "pwrite"):
                    continue
            out.write(json.dumps(e, separators=(",", ":"), ensure_ascii=False) + "\n")
            n_out += 1
        out.write("]\n")
    return n_in, n_out


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--ids", choices=("swap", "keep"), default="swap")
    ap.add_argument("src")
    ap.add_argument("dst")
    a = ap.parse_args(argv)
    n_in, n_out = convert(a.src, a.dst, a.ids == "swap")
    print(f"{a.src}: {n_in} records in, {n_out} out ({n_in - n_out} dropped)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
