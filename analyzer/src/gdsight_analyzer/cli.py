"""gdsight-analyze [--json FILE|-] TRACE.pfw.gz

Report what happened to each I/O operation of a GDSight trace, across the layers: for each process
and kind of operation, how many operations on how many threads, the bytes they asked for, the
route they took, and what the NVMe device did for them, with the basis each command was attributed
on. It reports; it does not diagnose.

Exit status: 0, or 2 for a trace it cannot read. A reader that stops early (gdsight-analyze ... |
head) is not an error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from .attribute import analyze
from .load import TraceError, load
from .report import summarize, text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="gdsight-analyze",
        description="Report what happened to each I/O operation of a GDSight trace, across the layers.")
    ap.add_argument("trace", help="a trace written by gdsight-trace (.pfw.gz)")
    ap.add_argument("--json", metavar="FILE", help="also write the numbers as JSON to FILE ('-' for stdout, "
                                                    "instead of the text)")
    args = ap.parse_args(argv)
    try:
        trace = load(args.trace)
    except TraceError as e:
        print(f"gdsight-analyze: {e}", file=sys.stderr)
        return 2
    summary = summarize(analyze(trace))
    if args.json and args.json != "-":
        with open(args.json, "w") as f:
            json.dump(summary, f, indent=1)
            f.write("\n")
    try:
        sys.stdout.write(json.dumps(summary, indent=1) + "\n" if args.json == "-" else text(summary))
        sys.stdout.flush()
    except BrokenPipeError:
        # The reader stopped early. Point stdout at /dev/null, so that the flush at exit does not
        # fail again (the pattern the Python docs give for SIGPIPE).
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    return 0
