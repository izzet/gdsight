"""The report: per process, per kind of operation, route and file; then the device. As text
(GIOmeter's layout: lowercase section names, yes/- for what the trace has) and as JSON."""

from __future__ import annotations

import collections
import os
from typing import Dict, List, Optional, Tuple

from .attribute import BASES, REASONS, Result
from .ops import Op

KIB = 1024


def fmt_bytes(n: float) -> str:
    for unit, scale in (("GiB", KIB ** 3), ("MiB", KIB ** 2), ("KiB", KIB)):
        if n >= scale:
            return f"{n / scale:.1f} {unit}"
    return f"{int(n)} B"


def fmt_size(n: int) -> str:
    """An operation size, exact below 1 MiB (4095 B is not 4 KiB)."""
    for unit, scale in (("MiB", KIB ** 2), ("KiB", KIB)):
        if n >= scale and n % scale == 0:
            return f"{n // scale} {unit}"
    return f"{n} B" if n < KIB ** 2 else fmt_bytes(n)


def busy_seconds(ops: List[Op]) -> float:
    """Wall time during which at least one of the operations was in flight."""
    total, cur_s, cur_e = 0, None, None
    for s, e in sorted((o.start, o.end) for o in ops):
        if cur_e is None or s > cur_e:
            if cur_e is not None:
                total += cur_e - cur_s
            cur_s, cur_e = s, e
        else:
            cur_e = max(cur_e, e)
    if cur_e is not None:
        total += cur_e - cur_s
    return total / 1e6


_NOT_DATA = ("/proc/", "/sys/", "/dev/", "/etc/", "/usr/", "/lib", "/opt/", "/run/", "/var/", "/snap/",
             "site-packages", "dist-packages", "/.cache/", "__pycache__")
_NOT_DATA_EXT = (".so", ".py", ".pyc", ".json", ".log", ".txt", ".cfg", ".conf")


def is_data_file(path: str) -> bool:
    """GIOmeter's guess at what is an application's data file rather than a library, a config file
    or a system file (src/ops.cpp is_data_file, without /tmp)."""
    if not path.startswith("/") or ".so." in path:
        return False
    return not any(b in path for b in _NOT_DATA) and not path.endswith(_NOT_DATA_EXT)


def _dev(dev: int) -> str:
    return f"{os.major(dev)}:{os.minor(dev)}"


def file_of(o: Op, res: Result) -> Tuple[str, bool]:
    """(label, shown on its own): the operation's file as the trace has it."""
    if o.layer == "cufile":
        if o.fh is None:
            return "-", True
        dev_ino = res.records.handles.get(o.fh)
        if dev_ino:
            return f"inode {dev_ino[1]} on {_dev(dev_ino[0])}", True
        return f"handle {o.fh:#x}", True
    if o.fhash is None:
        return "-", True
    path = res.trace.files.get(o.fhash)
    if path is None:
        return f"hash {o.fhash}", True
    return path, is_data_file(path)


def summarize(res: Result) -> dict:
    tr, rec = res.trace, res.records
    cats = set(tr.categories)
    synced = any(c.sync is not None for c in rec.commands)
    route_cat = [c for c in ("nvidiafs", "p2pdma") if c in cats]
    layers = [
        ("cufile", "cufile" in cats, "cuFile calls", "the cuFile probes (in the default host config)"),
        ("sys_io", "sys_io" in cats, "system calls", "the sys_io probes (in the default host config)"),
        ("kernel route", bool(route_cat),
         {"nvidiafs": "nvidia-fs markers", "p2pdma": "P2PDMA mappings"}.get(route_cat[0], "") if route_cat else "",
         "no nvidia-fs or P2PDMA events"),
        ("nvme", bool(rec.commands), "NVMe commands" + (", with corr_id and sync" if synced else ""),
         "no NVMe commands"),
        ("cudamem", "cudamem" in cats, "CUDA memory copies", "gdsight-trace -p cudamem"),
        ("extent map", False, "", "not recorded by gdsight-trace yet: address basis not measured"),
    ]

    # Processes reported: those that made cuFile calls or had device commands attributed.
    ops_by_pid: Dict[int, List[Op]] = collections.defaultdict(list)
    for o in rec.ops:
        ops_by_pid[o.pid].append(o)
    shown = sorted(p for p, ops in ops_by_pid.items()
                   if any(o.layer == "cufile" for o in ops) or any(o.cmds for o in ops))
    processes = []
    for pid in shown:
        groups: Dict[tuple, List[Op]] = collections.defaultdict(list)
        own: Dict[str, bool] = {}
        for o in ops_by_pid[pid]:
            label, own[label] = file_of(o, res)
            groups[(o.layer, o.name, o.entry, o.route, label)].append(o)
        blocks = []
        # A file that is not a data file and got no device commands folds into one block per kind
        # of operation and route.
        folded: Dict[tuple, List[List[Op]]] = collections.defaultdict(list)
        for key, ops in groups.items():
            if own[key[-1]] or any(o.cmds for o in ops):
                blocks.append(_block(key[:4], key[-1], 1, ops))
            else:
                folded[key[:4]].append(ops)
        for key, lists in folded.items():
            blocks.append(_block(key, None, len(lists), [o for ops in lists for o in ops]))
        blocks.sort(key=lambda b: (b["layer"] != "cufile", b["file"] is None, -b["device"]["bytes"],
                                   -b["requested"]))
        processes.append({"pid": pid, "groups": blocks})
    others = {p: ops for p, ops in ops_by_pid.items() if p not in set(shown)}

    by_op = collections.Counter(c.op for c in rec.commands)
    return {
        "trace": tr.path,
        "events": tr.count,
        "layers": [{"layer": n, "recorded": r, "what": w, "hint": h} for n, r, w, h in layers],
        "processes": processes,
        "other_processes": {"processes": len(others), "ops": sum(len(v) for v in others.values())},
        "device": {
            "cmds": len(rec.commands),
            "bytes": sum(c.size for c in rec.commands),
            "read": by_op.get(0, 0), "write": by_op.get(1, 0),
            "other": len(rec.commands) - by_op.get(0, 0) - by_op.get(1, 0),
            "attributed": {b: (res.attributed.get(b, 0) if b != "address" else None) for b in BASES},
            "not_attributed": {r: res.unattributed.get(r, 0) for r in REASONS},
        },
        "files": {"names": len(tr.files)},
        "notes": _notes(res),
        "seconds": {"read": round(tr.seconds, 3), "analyze": round(res.seconds, 3)},
    }


def _block(key, file: Optional[str], files: int, ops: List[Op]) -> dict:
    layer, name, entry, route = key
    sizes = collections.Counter(o.size for o in ops).most_common()
    req = sum(o.size for o in ops)
    dev = sum(o.dev_bytes for o in ops)
    basis = collections.Counter()
    for o in ops:
        basis.update(o.basis)
    return {
        "layer": layer, "op": name, "batch_entry": entry, "route": route,
        "file": file, "files": files,
        "ops": len(ops), "threads": len({(o.pid, o.tid) for o in ops}),
        "time_s": round(busy_seconds(ops), 6), "requested": req,
        "sizes": [[s, n] for s, n in sizes],
        "device": {"cmds": sum(o.cmds for o in ops), "bytes": dev,
                   "amplification": round(dev / req, 4) if req else None,
                   "basis": {b: basis.get(b, 0) for b in BASES if b != "address"}},
        "route_basis": collections.Counter(o.route_basis for o in ops).most_common(1)[0][0],
    }


def _notes(res: Result) -> List[str]:
    notes = []
    if any(o.entry for o in res.ops):
        notes.append("a batch's entries count as one operation (they share its corr_id and are in "
                     "flight together): its commands go to its first entry; only addresses split them")
    hashes = {o.fhash for o in res.ops if o.fhash is not None}
    unresolved = sum(1 for h in hashes if h not in res.trace.files)
    if unresolved:
        notes.append(f"{unresolved} of {len(hashes)} file hashes have no name in the trace")
    if res.copies_unattributed:
        notes.append(f"{res.copies_unattributed} of {res.records.copies_total} CUDA copies outside any "
                     "cuFile call")
    return notes


def text(s: dict) -> str:
    out = [f"trace  {os.path.basename(s['trace'])}  ({s['events']} events)", "", "layers"]
    for l in s["layers"]:
        mark = "yes" if l["recorded"] else " - "
        what = l["what"] if l["recorded"] else f"({l['hint']})"
        out.append(f"  {mark} {l['layer']:<14}{what}")
    for p in s["processes"]:
        out += ["", f"process {p['pid']}"]
        for g in p["groups"]:
            name = g["op"] + (" entries" if g["batch_entry"] else "")
            where = (f"file {g['file']}" if g["file"] is not None
                     else f"{g['files']} other file{'s' if g['files'] != 1 else ''}")
            out.append(f"  {name}  route={g['route']}  {where}")
            sizes = "  ".join(f"{fmt_size(sz)} x{n}" for sz, n in g["sizes"][:3])
            if len(g["sizes"]) > 3:
                sizes += f"  (+{len(g['sizes']) - 3} sizes)"
            out.append(f"    ops={g['ops']} threads={g['threads']} time={g['time_s']:.3f} s  "
                       f"requested={fmt_bytes(g['requested'])}  sizes: {sizes}")
            d = g["device"]
            if d["cmds"]:
                amp = f" ({d['amplification']:.2f}x)" if d["amplification"] is not None else ""
                basis = "  ".join(f"{b} {n}" for b, n in d["basis"].items() if n)
                out.append(f"    device: cmds={d['cmds']} bytes={fmt_bytes(d['bytes'])}{amp}  basis: {basis}")
            else:
                out.append("    device: cmds=0")
    o = s["other_processes"]
    if o["processes"]:
        out += ["", f"other processes  {o['processes']}, with {o['ops']} POSIX calls and no device commands"]
    d = s["device"]
    out += ["", "device"]
    if d["cmds"]:
        other = f", other {d['other']}" if d["other"] else ""
        out.append(f"  nvme  cmds={d['cmds']} bytes={fmt_bytes(d['bytes'])}  "
                   f"(read {d['read']}, write {d['write']}{other})")
        att = "  ".join(f"{b} {'-' if n is None else n}" for b, n in d["attributed"].items())
        out.append(f"  attributed  {att}")
        na = {r: n for r, n in d["not_attributed"].items() if n}
        if na:
            out.append(f"  not attributed  {sum(na.values())}  (" +
                       ", ".join(f"{r} {n}" if len(na) > 1 else r for r, n in na.items()) + ")")
        else:
            out.append("  not attributed  0")
    else:
        out.append("  nvme  no commands in the trace")
    if s["notes"]:
        out += ["", "notes"] + [f"  {n}" for n in s["notes"]]
    out += ["", f"[read {s['seconds']['read']:.2f} s, analyze {s['seconds']['analyze']:.2f} s, "
                f"{s['events']} events]"]
    return "\n".join(out) + "\n"
