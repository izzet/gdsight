#!/usr/bin/env python3
"""h2h_extract.py — summarize what each tool of an E32 head-to-head run (workloads/survey/h2h_runs.sh) reports.

For each CASE_TOOL output in OUTDIR, prints one JSON object per case with what that tool's own output says:
  base     exit code, app stdout line, device read/write commands and bytes (/proc/diskstats delta), mean request
           size (iostat), nvidia-fs read counter delta
  stats    exit code, last gds_stats snapshot that parsed, lines naming read/write counts and errors
  strace   counts per syscall, pread64/pwrite64 return-size histogram, files the large/small reads went to
  nsys     diagnostics with errors, top NVTX ranges, CUDA copies by kind and size, CUDA API counts, eBPF syscall counts,
           GDS user-space counters and storage-device counters (sums of non-zero samples)
  rc       runtime-check verdict and its main evidence fields
  gdsight  event counts by name (op_table.py output is produced separately)
Standard library only, except that nsys reports are exported to SQLite with the nsys binary given by --nsys.
Usage: h2h_extract.py OUTDIR [--nsys PATH] [--cases c3 f5 f4]
"""
from __future__ import annotations

import argparse, collections, gzip, json, os, re, sqlite3, subprocess

ap = argparse.ArgumentParser()
ap.add_argument("outdir")
ap.add_argument("--nsys", default="/opt/nvidia/nsight-systems/2026.5.2/bin/nsys")
ap.add_argument("--cases", nargs="*", default=["c3", "f5", "f4"])
a = ap.parse_args()
P = lambda *x: os.path.join(a.outdir, *x)  # noqa: E731
log = {}
for ln in open(P("h2h.log")):
    m = re.match(r"\S+ (\w+) (\w+) rc=(\d+) wall=([\d.]+)", ln)
    if m:
        log[(m[1], m[2])] = dict(rc=int(m[3]), wall_s=float(m[4]))


def last_line(path, pat):
    try:
        return [l.strip() for l in open(path, errors="replace") if re.search(pat, l)][-1][:300]
    except (OSError, IndexError):
        return None


def diskstats(path):
    s = open(path).read()
    f = s.split("## nvidia-fs")[0].split()
    # major minor name reads rmerged rsectors rms writes wmerged wsectors ...
    r = dict(reads=int(f[5]), rsect=int(f[7]), writes=int(f[9]), wsect=int(f[11]))
    m = re.search(r"Reads\s*:\s*n=(\d+)", s)
    r["nvfs_reads"] = int(m[1]) if m else None
    return r


def base(c):
    o = P(f"{c}_base")
    pre, post = diskstats(o + ".pre"), diskstats(o + ".post")
    d = {k: (post[k] - pre[k]) if post[k] is not None and pre[k] is not None else None for k in pre}
    sz = []
    for l in open(o + ".iostat", errors="replace"):
        f = l.split()
        if f and f[0] == "nvme1n1" and float(f[1]) > 0:
            sz.append(float(f[1]))
    hdr = [l.split() for l in open(o + ".iostat") if l.startswith("Device")]
    rq = None
    if hdr:
        h = hdr[0]; i = h.index("rareq-sz") if "rareq-sz" in h else None
        vals = [float(l.split()[i]) for l in open(o + ".iostat") if l.startswith("nvme1n1") and float(l.split()[1]) > 0] if i else []
        rq = round(sum(vals) / len(vals), 1) if vals else None
    return dict(app=last_line(o + ".out", r"\S"), dev_read_cmds=d["reads"], dev_read_MiB=round(d["rsect"] * 512 / 2**20, 1),
                dev_write_cmds=d["writes"], dev_write_MiB=round(d["wsect"] * 512 / 2**20, 1),
                iostat_mean_rareq_kB=rq, nvfs_read_delta=d["nvfs_reads"])


def stats(c):
    o = P(f"{c}_stats")
    try:
        s = open(o + ".gds_stats", errors="replace").read()
    except OSError:
        return None
    snaps = [x for x in s.split("## ") if x.strip()]
    good = [x for x in snaps if re.search(r"Read|READ", x) and "rror" not in x.splitlines()[1:2][0] if len(x.splitlines()) > 1]
    errs = collections.Counter(l.strip()[:120] for x in snaps for l in x.splitlines()[1:] if re.search(r"rror|failed|mismatch|not", l))
    last = good[-1] if good else ""
    keep = [l.rstrip() for l in last.splitlines()[1:] if re.search(r"(?i)read|write|path|p2p|nvfs|posix|compat|bounce|io size|gpu|unalign", l)]
    return dict(snapshots=len(snaps), parsed_snapshots=len(good), errors=errs.most_common(4), last_snapshot=keep[:40])


def strace(c):
    o = P(f"{c}_strace.strace")
    if not os.path.exists(o):
        return None
    calls = collections.Counter(); sizes = collections.defaultdict(collections.Counter); fds = {}; dest = collections.Counter()
    # With -f, a call that another thread interrupts is split: "PID T name(args <unfinished ...>" then
    # "PID T <... name resumed>rest) = RET". Join the halves per thread.
    rx = re.compile(r"^(\d+)\s+\S+\s+(\w+)\((.*)\)\s+=\s+(-?\d+|\?)")
    rx_unf = re.compile(r"^(\d+)\s+\S+\s+(\w+)\((.*) <unfinished \.\.\.>$")
    rx_res = re.compile(r"^(\d+)\s+\S+\s+<\.\.\. (\w+) resumed>(.*)\)\s+=\s+(-?\d+|\?)")
    pending = {}
    for l in open(o, errors="replace"):
        l = l.rstrip("\n")
        m = rx_unf.match(l)
        if m:
            pending[m[1]] = (m[2], m[3]); continue
        m = rx_res.match(l)
        if m:
            name0, args0 = pending.pop(m[1], (m[2], ""))
            pid, name, args, ret = m[1], name0, args0 + m[3], m[4]
        else:
            m = rx.match(l)
            if not m:
                continue
            pid, name, args, ret = m.groups()
        calls[name] += 1
        if name == "openat" and ret.isdigit() or (name == "openat" and ret.lstrip("-").isdigit() and int(ret) >= 0):
            p = re.search(r'"([^"]*)"', args); fds[(pid, ret)] = p[1] if p else "?"; fds[ret] = p[1] if p else "?"
        if name in ("pread64", "pwrite64") and ret.lstrip("-").isdigit():
            n = int(ret); sizes[name][n] += 1
            fd = args.split(",")[0]
            dest[(name, os.path.basename(fds.get(fd, "fd" + fd)), "small" if n < 16384 else "large")] += 1
    return dict(calls=calls.most_common(12), sizes={k: v.most_common(6) for k, v in sizes.items()},
                by_file=[(" ".join(k), v) for k, v in dest.most_common(8)])


def nsys(c):
    rep = P(f"{c}_nsys.nsys-rep"); db = P(f"{c}_nsys.sqlite")
    if not os.path.exists(rep):
        return None
    if not os.path.exists(db):
        subprocess.run([a.nsys, "export", "--type", "sqlite", "--force-overwrite", "true", "-o", db, rep],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    q = sqlite3.connect(db)
    S = dict(q.execute("select id,value from StringIds"))
    tables = {r[0] for r in q.execute("select name from sqlite_master where type='table'")}
    r = {}
    if "DIAGNOSTIC_EVENT" in tables:
        r["diag_problems"] = [t for (t,) in q.execute("select text from DIAGNOSTIC_EVENT")
                              if t and re.search(r"(?i)fail|error|not supported|not loaded|might have not", t)]
    if "NVTX_EVENTS" in tables:
        r["nvtx_top"] = collections.Counter((t or S.get(i, "?"))[:90] for t, i in q.execute("select text,textId from NVTX_EVENTS")).most_common(10)
    if "CUPTI_ACTIVITY_KIND_MEMCPY" in tables:
        kinds = {1: "HtoD", 2: "DtoH", 8: "DtoD", 10: "PtoP", 9: "HtoH"}
        r["cuda_copies"] = [(kinds.get(k, k), b, n) for (k, b), n in collections.Counter(
            q.execute("select copyKind,bytes from CUPTI_ACTIVITY_KIND_MEMCPY")).most_common(6)]
    if "CUPTI_ACTIVITY_KIND_RUNTIME" in tables:
        r["cuda_api_top"] = collections.Counter(S.get(i) for (i,) in q.execute("select nameId from CUPTI_ACTIVITY_KIND_RUNTIME")).most_common(8)
    if "SYSCALL" in tables:
        r["syscalls_top"] = [x for x in collections.Counter(S.get(i, i) for (i,) in q.execute("select nameId from SYSCALL")).most_common(30)
                             if x[0] in ("pread64", "pwrite64", "read", "write", "ioctl", "io_uring_enter", "preadv2", "pwritev2", "openat")]
    if "OSRT_API" in tables:
        r["osrt_io"] = [x for x in collections.Counter(S.get(i) for (i,) in q.execute("select nameId from OSRT_API")).most_common(40)
                        if x[0] and re.match(r"p?(read|write)", x[0])]
    if "GENERIC_EVENT_TYPE_FIELDS" in tables:
        F = {(t, i): S[n] for t, i, n in q.execute("select typeId,fieldIdx,fieldNameId from GENERIC_EVENT_TYPE_FIELDS")}
        T = {r[0]: S.get(r[2], str(r[0])) for r in q.execute("select * from GENERIC_EVENT_TYPES")}  # (id, parent, nameId, ...)
        agg = collections.defaultdict(list)
        for t, i, iv, uv, fv, dv in q.execute("select e.typeId,d.fieldIdx,d.intVal,d.uintVal,d.floatVal,d.doubleVal "
                                               "from GENERIC_EVENTS e join GENERIC_EVENT_DATA d using(genericEventId)"):
            if "Timestamp" in F[(t, i)]:
                continue
            v = next((x for x in (iv, uv, fv, dv) if x is not None), 0)
            agg[(T[t][:24], F[(t, i)])].append(v)
        r["counters"] = {f"{k[0]}: {k[1]}": dict(samples=len(v), nonzero=sum(1 for x in v if x),
                                                 sum=float(f"{sum(v):.4g}"), max=float(f"{max(v):.4g}"))
                         for k, v in agg.items() if any(v)}
        r["counters_all_zero"] = sorted(f"{k[0]}: {k[1]}" for k, v in agg.items() if not any(v))
    return r


def rc(c):
    try:
        j = json.load(open(P(f"{c}_rc.json")))
    except (OSError, ValueError):
        return dict(error=last_line(P(f"{c}_rc.err"), r"\S"))
    keep = {}
    def walk(x, path=""):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, f"{path}.{k}" if path else k)
        elif re.search(r"(?i)verdict|status|summary|diagnos|route|message|kernel_counts|p2p|bounce|staged|reason", path):
            keep[path] = x if not isinstance(x, list) else x[:6]
    walk(j)
    return {k: v for k, v in list(keep.items())[:30]}


def gdsight(c):
    t = P(f"{c}_gdsight.pfw.gz")
    if not os.path.exists(t):
        return dict(error=last_line(P(f"{c}_gdsight.out"), r"TRACE|rror"))
    n = collections.Counter()
    for ln in gzip.open(t, "rt", errors="replace"):
        ln = ln.strip().rstrip(",")
        if ln[:1] == "{":
            m = re.search(r'"name":\s*"([^"]+)"', ln)
            if m:
                n[m[1]] += 1
    return dict(events=n.most_common(25))


for c in a.cases:
    out = dict(case=c)
    for t, f in (("base", base), ("stats", stats), ("strace", strace), ("nsys", nsys), ("rc", rc), ("gdsight", gdsight)):
        try:
            out[t] = dict(run=log.get((c, t)), **(f(c) or {}))
        except Exception as e:  # keep going; report what broke
            out[t] = dict(run=log.get((c, t)), extract_error=repr(e))
    print(json.dumps(out, indent=1, default=str))
