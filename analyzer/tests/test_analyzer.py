"""Tests on tiny hand-written traces in the plugin build's format, each with a known answer.

Run from analyzer/: python -m unittest discover -s tests
"""

import gzip
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from gdsight_analyzer import analyze, load
from gdsight_analyzer.cli import main
from gdsight_analyzer.load import TraceError
from gdsight_analyzer.report import summarize

P = 100  # the application's process


def ev(name, cat, ts, dur=0, pid=P, tid=P, **args):
    return {"name": name, "cat": cat, "ph": "X", "ts": ts, "dur": dur, "pid": pid, "tid": tid, "args": args}


def sh(h, path):
    return {"name": "SH", "cat": "M", "ph": "M", "args": {"hash": h, "value": path}}


def nvme(ts, tid=P, pid=P, size=4096, **args):
    return ev("nvme_setup_cmd", "nvme", ts, 0, pid, tid, size=size, sector=8, op=args.pop("op", 0), **args)


class TraceCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.cache = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = os.path.join(self.dir.name, "cache")  # dftracer-utils' index

    def tearDown(self):
        if self.cache is None:
            os.environ.pop("XDG_CACHE_HOME", None)
        else:
            os.environ["XDG_CACHE_HOME"] = self.cache
        self.dir.cleanup()

    def write(self, events, name="t.pfw.gz"):
        path = os.path.join(self.dir.name, name)
        with gzip.open(path, "wt") as f:
            f.write("[\n")
            for i, e in enumerate(events):
                f.write(json.dumps(dict(e, id=i)) + "\n")
            f.write("]\n")
        return path

    def run_on(self, events):
        return analyze(load(self.write(events)))

    def op(self, res, name, **match):
        found = [o for o in res.ops if o.name == name and all(getattr(o, k) == v for k, v in match.items())]
        self.assertEqual(len(found), 1, f"{name} {match}: {found}")
        return found[0]


class Bases(TraceCase):
    def test_corr_id_needs_sync(self):
        res = self.run_on([
            ev("cuFileRead", "cufile", 1000, 100, size=4096, offset=0, buf=1 << 40, corr_id=7),
            nvme(1050, tid=200, corr_id=7, sync=1),  # cuFile's worker thread: corr_id basis
            nvme(1060, tid=201, corr_id=7, sync=0),  # stale corr_id: not used; the call is sole
        ])
        o = self.op(res, "cuFileRead")
        self.assertEqual((o.cmds, o.dev_bytes), (2, 8192))
        self.assertEqual(dict(o.basis), {"corr_id": 1, "sole": 1})

    def test_thread_then_sole(self):
        res = self.run_on([
            ev("pread64", "sys_io", 2000, 50, tid=101, req=3072, size=3072, offset=0, buf=1, fhash=11),
            ev("pread64", "sys_io", 2020, 100, tid=102, req=3072, size=3072, offset=4096, buf=1, fhash=11),
            nvme(2010, tid=101, size=8192),  # on 101's thread while 101's read is open
            nvme(2100, tid=900, size=8192),  # only 102's read is in flight
        ])
        a, b = self.op(res, "pread64", tid=101), self.op(res, "pread64", tid=102)
        self.assertEqual((dict(a.basis), dict(b.basis)), ({"thread": 1}, {"sole": 1}))
        self.assertEqual(res.attributed, {"thread": 1, "sole": 1})

    def test_reasons(self):
        res = self.run_on([
            ev("pread64", "sys_io", 4000, 100, tid=103, req=4096, size=4096, offset=0),
            ev("pread64", "sys_io", 4000, 100, tid=104, req=4096, size=4096, offset=8192),
            nvme(4050, tid=998),  # two in flight
            nvme(9000, tid=997),  # none in flight
            nvme(4050, pid=300, tid=300),  # a process with no operations
        ])
        self.assertEqual(dict(res.unattributed), {"several in flight": 1, "no operation in flight": 1,
                                                  "another process": 1})
        self.assertEqual(sum(res.attributed.values()), 0)


class Routes(TraceCase):
    def test_direct(self):
        res = self.run_on([
            ev("cuFileRead", "cufile", 1000, 100, size=1 << 20, offset=0, buf=1 << 40, corr_id=7),
            ev("pci_p2pdma_map_segment", "p2pdma", 1010, 0, tid=200, corr_id=7),
        ])
        self.assertEqual(self.op(res, "cuFileRead").route, "direct")

    def test_direct_staged_by_copies(self):
        res = self.run_on([
            ev("cuFileRead", "cufile", 1000, 100, size=1 << 20, offset=0, buf=1 << 40, corr_id=7),
            ev("pci_p2pdma_map_segment", "p2pdma", 1010, 0, tid=200, corr_id=7),
            ev("cudaMemcpyAsync", "cudamem", 1050, 10, size=1 << 20, kind=3, buf=1 << 40),  # DtoD
            ev("cudaMemcpy", "cudamem", 5000, 10, size=1 << 20, kind=1, buf=1 << 40),  # outside the call
        ])
        self.assertEqual(self.op(res, "cuFileRead").route, "direct_staged")
        self.assertEqual(res.copies_unattributed, 1)

    def test_host_staged_by_nested_reads(self):
        res = self.run_on([
            ev("cuFileRead", "cufile", 1000, 100, size=1 << 20, offset=0, buf=1 << 40, corr_id=7),
            ev("pread64", "sys_io", 1010, 50, req=1 << 20, size=1 << 20, offset=0, buf=4096, fhash=11),
        ])
        o = self.op(res, "cuFileRead")
        self.assertEqual((o.route, o.nested_reads), ("host_staged", 1))
        self.assertFalse(any(x.layer == "posix" for x in res.ops))  # cuFile's read is not an operation

    def test_nvidia_fs_buffer_mapping_is_not_staging(self):
        # An unregistered buffer: nvidia-fs maps it inside the call, then reads straight into it.
        def nvfs(name, ts, corr):
            return ev(name, "nvidiafs", ts, 0, corr_id=corr)

        res = self.run_on([
            ev("cuFileRead", "cufile", 1000, 100, size=1 << 20, offset=0, buf=1 << 40, corr_id=7),
            nvfs("nvfs_mgroup_pin_shadow_pages", 1010, 7),
            nvfs("nvfs_io_start_op", 1020, 7),
            nvfs("nvfs_get_p2p_dma_mapping", 1030, 7),
            ev("cuFileRead", "cufile", 2000, 100, size=1 << 20, offset=1 << 20, buf=1 << 40, corr_id=8),
            nvfs("nvfs_mgroup_pin_shadow_pages", 2010, 8),
        ])
        self.assertEqual([o.route for o in res.ops], ["direct", "unknown"])

    def test_posix(self):
        res = self.run_on([ev("read", "sys_io", 1000, 10, req=100, size=100)])
        self.assertEqual(self.op(res, "read").route, "posix")


class Batches(TraceCase):
    def test_entries_are_one_operation_for_time_bases(self):
        res = self.run_on([
            ev("cuFileBatchIOSubmit", "cufile", 1000, 0, offset=0, size=4096, corr_id=9, cookie=0, entry=0, fh=5),
            ev("cuFileBatchIOSubmit", "cufile", 1000, 0, offset=8192, size=4096, corr_id=9, cookie=1, entry=1, fh=5),
            ev("cuFileBatchIOSubmit", "cufile", 1000, 20, offset=0, size=8192, corr_id=9, count=2),
            ev("cuFileBatchIOGetStatus", "cufile", 1500, 0, cookie=0),
            ev("cuFileBatchIOGetStatus", "cufile", 1600, 0, cookie=1),
            nvme(1200, tid=201),
            nvme(1300, tid=202),
            ev("pci_p2pdma_map_segment", "p2pdma", 1010, 0, tid=200, corr_id=9),
        ])
        entries = [o for o in res.ops if o.entry]
        self.assertEqual([(o.start, o.end) for o in entries], [(1000, 1500), (1000, 1600)])
        self.assertEqual([o.cmds for o in entries], [2, 0])  # the batch's commands, on its first entry
        self.assertEqual(res.attributed, {"sole": 2})
        self.assertEqual({o.route for o in entries}, {"direct"})
        g = summarize(res)["processes"][0]["groups"]
        self.assertEqual(len(g), 1)
        self.assertEqual((g[0]["ops"], g[0]["device"]["cmds"]), (2, 2))


class Files(TraceCase):
    def test_names_and_handles(self):
        res = self.run_on([
            sh(11, "/data/train.bin"),
            sh(12, "/usr/lib/libfoo.so.1"),
            ev("cuFileHandleRegister", "cufile", 500, 10, fh=77, dev=2051, ino=5, corr_id=1),
            ev("cuFileRead", "cufile", 1000, 100, size=4096, offset=0, buf=1 << 40, corr_id=7, fh=77),
            ev("pread64", "sys_io", 2000, 50, tid=101, req=3072, size=3072, offset=0, fhash=11),
            ev("pread64", "sys_io", 3000, 50, tid=101, req=832, size=832, offset=0, fhash=12),
        ])
        files = {(g["op"], g["file"], g["files"]) for g in summarize(res)["processes"][0]["groups"]}
        self.assertEqual(files, {("cuFileRead", "inode 5 on 8:3", 1), ("pread64", "/data/train.bin", 1),
                                 ("pread64", None, 1)})  # the library folds into "1 other file"


class Inputs(TraceCase):
    def test_old_trace_rejected(self):
        path = self.write([ev("pread64", "custom1", 1000, 10, size=1)])
        with self.assertRaises(TraceError):
            load(path)
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            self.assertEqual(main([path]), 2)
        self.assertIn("before the DataCrumbs plugin build", err.getvalue())

    def test_text_and_json(self):
        path = self.write([
            ev("cuFileRead", "cufile", 1000, 100, size=4096, offset=0, buf=1 << 40, corr_id=7),
            nvme(1050, tid=200, corr_id=7, sync=1),
        ])
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main([path]), 0)
        self.assertIn("device: cmds=1 bytes=4.0 KiB (1.00x)  basis: corr_id 1", out.getvalue())
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["--json", "-", path]), 0)
        s = json.loads(out.getvalue())
        self.assertEqual(s["device"]["attributed"], {"address": None, "corr_id": 1, "thread": 0, "sole": 0})

    def test_reader_that_stops_early(self):
        """gdsight-analyze ... | head: no traceback, status 0, and a --json FILE is still written."""
        path = self.write([ev("cuFileRead", "cufile", 1000, 100, size=4096, offset=0, buf=1 << 40, corr_id=7)])
        out = os.path.join(self.dir.name, "out.json")
        for args in (["--json", out, path], ["--json", "-", path]):
            r, w = os.pipe()
            os.close(r)  # the reader is gone before the first byte: every write fails with EPIPE
            try:
                p = subprocess.run([sys.executable, "-m", "gdsight_analyzer", *args], stdout=w,
                                   stderr=subprocess.PIPE, text=True, timeout=300)
            finally:
                os.close(w)
            self.assertNotIn("Traceback", p.stderr, args)
            self.assertEqual(p.returncode, 0, args)
        with open(out) as f:
            self.assertEqual(json.load(f)["device"]["attributed"]["corr_id"], 0)


if __name__ == "__main__":
    unittest.main()
