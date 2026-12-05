"""Command-line entry point for ``video-qc``."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from .config import QCConfig
from .report import Report
from .run import check

_EXIT = {"PASS": 0, "FAIL": 1, "ERROR": 2}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="video-qc",
        description="Fail-closed video QC for FFmpeg. A failed probe is ERROR, never a pass.",
        epilog=(
            "exit codes: 0 PASS, 1 FAIL, 2 ERROR "
            "(including a missing file, a missing ffmpeg/ffprobe, or a probe that cannot be trusted)"
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)
    check_parser = sub.add_parser("check", help="Run QC checks on a media file")
    check_parser.add_argument("path", help="Media file to check")
    check_parser.add_argument(
        "--profile",
        choices=("short", "landscape"),
        default="short",
        help="short: 1080x1920, 3-60s. landscape: 1920x1080, 3-3600s (default: short)",
    )
    check_parser.add_argument("--captions", help="ASS captions file. Coverage is checked only when set")
    check_parser.add_argument("--json", action="store_true", help="Print the report as JSON")
    check_parser.add_argument("--width", type=int, help="Expected picture width in pixels")
    check_parser.add_argument("--height", type=int, help="Expected picture height in pixels")
    check_parser.add_argument("--min-duration", type=float, dest="min_duration", help="Minimum duration in seconds")
    check_parser.add_argument("--max-duration", type=float, dest="max_duration", help="Maximum duration in seconds")
    check_parser.add_argument("--sample-rate", type=int, dest="sample_rate", help="Expected audio sample rate in Hz")
    return parser


def config_from_args(args: argparse.Namespace) -> QCConfig:
    config = QCConfig.landscape() if args.profile == "landscape" else QCConfig.short()
    updates: dict[str, object] = {}
    if args.width is not None:
        updates["width"] = args.width
    if args.height is not None:
        updates["height"] = args.height
    if args.min_duration is not None:
        updates["min_duration_s"] = args.min_duration
    if args.max_duration is not None:
        updates["max_duration_s"] = args.max_duration
    if args.sample_rate is not None:
        updates["sample_rate"] = args.sample_rate
    if args.captions is not None:
        updates["captions"] = Path(args.captions)
    if updates:
        config = replace(config, **updates)
    return config


def format_table(report: Report) -> str:
    """One row per check: id, outcome, and a single-line detail."""
    rows: list[tuple[str, str, str]] = []
    for item in report.checks:
        detail = item.get("detail") or ""
        rows.append((str(item["id"]), str(item["outcome"]), " ".join(str(detail).split())))
    id_width = max([len("id"), *(len(row[0]) for row in rows)])
    outcome_width = max([len("outcome"), *(len(row[1]) for row in rows)])
    lines = [
        f"{'id':<{id_width}}  {'outcome':<{outcome_width}}  detail",
        f"{'-' * id_width}  {'-' * outcome_width}  ------",
    ]
    for check_id, outcome, detail in rows:
        lines.append(f"{check_id:<{id_width}}  {outcome:<{outcome_width}}  {detail}")
    lines.append(f"overall: {report.outcome}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    report = check(args.path, config_from_args(args))
    if args.json:
        json.dump(report.to_dict(), sys.stdout, indent=2)
        sys.stdout.write("\n")
    else:
        sys.stdout.write(format_table(report))
    return _EXIT[report.outcome]


def console_main() -> None:
    """Setuptools entry point. Turns the integer status into a process exit code."""
    raise SystemExit(main())
