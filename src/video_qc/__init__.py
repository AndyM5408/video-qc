"""Fail-closed video QC for FFmpeg.

Probes that time out, exit non-zero, or omit a required summary are ERROR.
Measurements outside a threshold are FAIL. ``passed`` is true only for PASS.
"""

from .binary import find_binary
from .config import QCConfig
from .parsers import (
    is_mp4_faststart,
    parse_blackdetect,
    parse_ebur128,
    parse_ffprobe_json,
    parse_silencedetect,
    subtitle_coverage_ratio,
)
from .probe import ProbeResult, run_probe
from .report import Report
from .run import check

__version__ = "0.1.0"

__all__ = [
    "ProbeResult",
    "QCConfig",
    "Report",
    "check",
    "find_binary",
    "is_mp4_faststart",
    "parse_blackdetect",
    "parse_ebur128",
    "parse_ffprobe_json",
    "parse_silencedetect",
    "run_probe",
    "subtitle_coverage_ratio",
]
