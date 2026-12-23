"""Read a GDSight trace (DataCrumbs .pfw or .pfw.gz) with dftracer-utils.

DataCrumbs writes DFTracer's event format, with two differences the built-in dftracer record
schema does not read: an event's file hash is an integer arg ("args.fhash"), and a file-name
record ("ph": "M", "name": "SH") carries "hash" and "value" rather than "name" and "value". The
schema below reads both.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field as dc_field
from typing import Dict, List, Optional

from dftracer.utils.schemas import Generic, field
from dftracer.utils.trace import TraceViewer

SCHEMA = "gdsight-datacrumbs"


class _DataCrumbs(Generic, id=SCHEMA):
    ph: str
    name: str = field(role="name")
    cat: Optional[str]
    ts: int = field(role="time", unit="us")
    dur: Optional[int] = field(role="duration", unit="us")
    pid: Optional[int] = field(role="entity")
    tid: Optional[int] = field(role="lane")
    source = (
        'data = where ph != "M";\n'
        'filenames = where ph == "M" and name == "SH" '
        "| select hash = args.hash, path = args.value | distinct;\n"
        "def args_fallback = true"
    )


class TraceError(Exception):
    """A trace this analyzer cannot read (exit status 2)."""


# Names that only traces from before the DataCrumbs plugin build use (docs/design/
# datacrumbs-plugins.md, "Event names"). Those traces also have pid and tid swapped.
OLD_CATEGORIES = {"custom1", "block"}
OLD_NAMES = {"batchentry", "batchdone", "nvfs_io"}


@dataclass
class Trace:
    path: str
    events: object  # dftracer.utils DataFrame, one row per event (metadata records left out)
    files: Dict[int, str]  # file hash -> path, from the trace's "SH" records
    count: int
    seconds: float  # time taken to read it
    categories: List[str] = dc_field(default_factory=list)
    names: List[str] = dc_field(default_factory=list)

    def has(self, column: str) -> bool:
        return column in self.events.columns


def columns(frame, *names: str) -> Dict[str, list]:
    """The named columns of a frame as Python lists; a column the frame lacks is all None."""
    n = len(frame)
    have = set(frame.columns)
    return {c: (frame[c].tolist() if c in have else [None] * n) for c in names}


def index_dir() -> str:
    """Where dftracer-utils keeps its index of the traces read: the user's cache, not a hidden
    folder beside the trace (which may be read-only, or someone else's)."""
    cache = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(cache, "gdsight", "dftindex")


def quiet_library() -> None:
    """dftracer-utils logs each step of building a trace's index at level info, on stderr: keep
    its warnings and errors only."""
    try:
        from dftracer.utils.runtime import set_log_level

        set_log_level("warn")
    except (ImportError, AttributeError):  # the API is young; a missing setter is not an error
        pass


def load(path: str) -> Trace:
    if not os.path.isfile(path):
        raise TraceError(f"{path}: no such file")
    start = time.monotonic()
    idx = index_dir()
    quiet_library()
    try:
        os.makedirs(idx, exist_ok=True)
        events = TraceViewer(path, index_dir=idx, record_schema=SCHEMA).collect()
        names = TraceViewer(path, index_dir=idx, record_schema=SCHEMA).duql("from filenames")
        names = names.collect() if hasattr(names, "collect") else names
    except Exception as e:  # dftracer-utils raises its own error types
        raise TraceError(f"{path}: cannot read it as a DataCrumbs trace ({e})") from e
    files = {}
    if len(names):
        for h, p in zip(names["hash"].tolist(), names["path"].tolist()):
            if h is not None and p is not None:
                files[int(h)] = str(p)
    if len(events) == 0 or "name" not in events.columns:
        raise TraceError(f"{path}: no events")
    categories = [c for c in events["cat"].unique().tolist() if c is not None] if "cat" in events.columns else []
    event_names = [n for n in events["name"].unique().tolist() if n is not None]
    old = sorted(set(categories) & OLD_CATEGORIES) + sorted(
        n for n in event_names if n in OLD_NAMES or n.startswith("libc_"))
    if old:
        raise TraceError(
            f"{path}: a trace from before the DataCrumbs plugin build (it has {', '.join(old[:4])}). "
            "gdsight-analyze reads traces from tracer/ builds only: older ones use other event "
            "names and have pid and tid swapped.")
    return Trace(path, events, files, len(events), time.monotonic() - start, categories, event_names)
