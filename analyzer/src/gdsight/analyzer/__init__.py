"""gdsight-analyze: what happened to each I/O operation of a GDSight trace, across the layers.

It reports; it does not diagnose (GIOmeter does). See docs/design/analyzer.md.
"""

__all__ = ["analyze", "load"]

from .attribute import analyze
from .load import load
