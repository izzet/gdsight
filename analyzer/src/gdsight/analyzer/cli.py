"""gdsight-analyze [--json FILE|-] TRACE.pfw.gz

Report what happened to each I/O operation of a GDSight trace, across the layers: for each process
and kind of operation, how many operations on how many threads, the bytes they asked for, the
route they took, and what the NVMe device did for them, with the basis each command was attributed
on. It reports; it does not diagnose.

Exit status: 0, or 2 for a trace it cannot read.
"""

from __future__ import annotations

import argparse
import json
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
    if args.json == "-":
        json.dump(summary, sys.stdout, indent=1)
        sys.stdout.write("\n")
        return 0
    sys.stdout.write(text(summary))
    if args.json:
        with open(args.json, "w") as f:
            json.dump(summary, f, indent=1)
            f.write("\n")
    return 0
