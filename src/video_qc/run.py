"""Fail-closed QC: score a measurement only after its probe succeeds."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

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
from .probe import probe_error_detail, probe_failed, run_probe, stderr_says_no_audio
from .report import Report, check_result, probe_error_check, with_outcome

CheckFn = Callable[[Path, QCConfig], Mapping[str, Any]]

FFMPEG_REQUIRED = "ffprobe and ffmpeg are required for QC (`brew install ffmpeg`)"
NO_AUDIO = "no audio stream"
SUMMARY_UNPARSED = (
    "probe_error: Summary present but integrated loudness or true peak could not be parsed"
)
LOUDNESS_OUT_OF_RANGE = "Integrated loudness or true peak out of range"


def _compact(value: float) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return f"{value:g}"


def _ffprobe_argv(binary: str, path: Path) -> list[str]:
    return [
        binary,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_streams",
        "-show_format",
        str(path),
    ]


def _decode_argv(binary: str, path: Path) -> list[str]:
    return [
        binary,
        "-hide_banner",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-i",
        str(path),
        "-f",
        "null",
        "-",
    ]


def _signal_argv(binary: str, path: Path, *, audio_filter: str | None = None, video_filter: str | None = None) -> list[str]:
    argv = [binary, "-hide_banner", "-nostdin", "-i", str(path)]
    if audio_filter is not None:
        argv.extend(["-af", audio_filter])
    if video_filter is not None:
        argv.extend(["-vf", video_filter])
    argv.extend(["-f", "null", "-"])
    return argv


def _has_audio(probe: Mapping[str, Any]) -> bool:
    return probe.get("audio_codec") is not None or probe.get("sample_rate") is not None


def _rules(config: QCConfig) -> dict[str, str]:
    container_parts = [
        config.format_token,
        f"{config.video_codec} video",
        f"{config.audio_codec} audio",
    ]
    if config.require_faststart:
        container_parts.append("faststart")
    coverage = int(round(config.captions_min_coverage * 100))
    return {
        "decode": "ffmpeg -v error -xerror decodes with no error output",
        "container": ", ".join(container_parts),
        "dimensions": f"{config.width}x{config.height} ({config.profile_name})",
        "duration": f"{_compact(config.min_duration_s)}s to {_compact(config.max_duration_s)}s",
        "fps": f"{_compact(config.fps_min)} to {_compact(config.fps_max)} fps, constant",
        "sample_rate": f"{config.sample_rate} Hz",
        "loudness": (
            f"{_compact(config.loudness_min_lufs)} to {_compact(config.loudness_max_lufs)} LUFS, "
            f"true peak <= {_compact(config.true_peak_max_dbtp)} dBTP"
        ),
        "silence": (
            f"No gap > {_compact(config.silence_min_gap_s)} s at {_compact(config.silence_noise_db)} dB"
        ),
        "black_frames": f"No black interval >= {_compact(config.black_min_interval_s)} s",
        "captions": f"Subtitle file exists and covers >= {coverage}% of duration",
    }


def _planned(config: QCConfig) -> list[tuple[str, str, str]]:
    rules = _rules(config)
    labels = {
        "decode": "Decode integrity",
        "container": "Container & codecs",
        "dimensions": "Dimensions",
        "duration": "Duration",
        "fps": "Frame rate",
        "sample_rate": "Sample rate",
        "loudness": "Loudness (EBU R128)",
        "silence": "Silence gaps",
        "black_frames": "Black frames",
        "captions": "Caption coverage",
    }
    ids = [
        "decode",
        "container",
        "dimensions",
        "duration",
        "fps",
        "sample_rate",
        "loudness",
    ]
    if config.silence_enabled:
        ids.append("silence")
    ids.append("black_frames")
    if config.captions is not None:
        ids.append("captions")
    return [(check_id, labels[check_id], rules[check_id]) for check_id in ids]


def _file_missing_checks(path: Path, config: QCConfig) -> list[dict[str, Any]]:
    detail = f"file not found: {path}"
    return [probe_error_check(check_id, label, rule, detail) for check_id, label, rule in _planned(config)]


def _audio_failure_detail(stderr: str) -> str | None:
    if stderr_says_no_audio(stderr):
        return NO_AUDIO
    return None


def _run_builtin(path: Path, config: QCConfig) -> list[dict[str, Any]]:
    rules = _rules(config)
    ffprobe_bin = find_binary(("ffprobe",))
    ffmpeg_bin = find_binary(("ffmpeg",))

    probe: dict[str, Any] | None = None
    ffprobe_detail: str | None = None
    if not ffprobe_bin:
        ffprobe_detail = FFMPEG_REQUIRED
    else:
        probe_run = run_probe(_ffprobe_argv(ffprobe_bin, path), timeout=config.ffprobe_timeout_s)
        if probe_failed(probe_run):
            ffprobe_detail = probe_error_detail(probe_run)
        else:
            try:
                probe = parse_ffprobe_json(probe_run.stdout)
            except (json.JSONDecodeError, ValueError, TypeError, KeyError, AttributeError):
                ffprobe_detail = probe_error_detail(probe_run, note="unparseable")

    no_audio = probe is not None and not _has_audio(probe)

    decode_detail: str | None
    if not ffmpeg_bin:
        decode_detail = FFMPEG_REQUIRED
    else:
        decode_run = run_probe(_decode_argv(ffmpeg_bin, path), timeout=config.ffmpeg_timeout_s)
        # A non-zero exit or any error text means the file did not decode cleanly.
        if probe_failed(decode_run) or decode_run.stderr.strip():
            decode_detail = probe_error_detail(decode_run)
        else:
            decode_detail = None

    loud: dict[str, float | None] | None = None
    loud_detail: str | None
    if not ffmpeg_bin:
        loud_detail = FFMPEG_REQUIRED
    elif no_audio:
        loud_detail = NO_AUDIO
    else:
        loud_run = run_probe(
            _signal_argv(ffmpeg_bin, path, audio_filter="ebur128=peak=true"),
            timeout=config.ffmpeg_timeout_s,
        )
        friendly = _audio_failure_detail(loud_run.stderr)
        if probe_failed(loud_run):
            loud_detail = friendly or probe_error_detail(loud_run)
        elif "Summary:" not in loud_run.stderr:
            # Progress-log I: / Peak: values are not a summary. Missing Summary is ERROR.
            loud_detail = friendly or probe_error_detail(loud_run, note="missing Summary")
        else:
            parsed = parse_ebur128(loud_run.stderr)
            if parsed["integrated_lufs"] is None or parsed["true_peak_dbtp"] is None:
                loud_detail = SUMMARY_UNPARSED
            else:
                loud = parsed
                loud_detail = None

    silences: list[dict[str, float]] | None = None
    silence_detail: str | None = None
    if config.silence_enabled:
        if not ffmpeg_bin:
            silence_detail = FFMPEG_REQUIRED
        elif no_audio:
            silence_detail = NO_AUDIO
        else:
            silence_filter = (
                f"silencedetect=n={_compact(config.silence_noise_db)}dB:"
                f"d={_compact(config.silence_min_gap_s)}"
            )
            silence_run = run_probe(
                _signal_argv(ffmpeg_bin, path, audio_filter=silence_filter),
                timeout=config.ffmpeg_timeout_s,
            )
            if probe_failed(silence_run):
                silence_detail = _audio_failure_detail(silence_run.stderr) or probe_error_detail(silence_run)
            else:
                silences = parse_silencedetect(silence_run.stderr)

    blacks: list[dict[str, float]] | None = None
    black_detail: str | None
    if not ffmpeg_bin:
        black_detail = FFMPEG_REQUIRED
    else:
        black_run = run_probe(
            _signal_argv(
                ffmpeg_bin,
                path,
                video_filter=f"blackdetect=d={_compact(config.black_min_interval_s)}",
            ),
            timeout=config.ffmpeg_timeout_s,
        )
        if probe_failed(black_run):
            black_detail = probe_error_detail(black_run)
        else:
            blacks = parse_blackdetect(black_run.stderr)
            black_detail = None

    checks: list[dict[str, Any]] = []

    if decode_detail is not None:
        checks.append(probe_error_check("decode", "Decode integrity", rules["decode"], decode_detail))
    else:
        checks.append(
            check_result(
                "decode",
                "Decode integrity",
                passed=True,
                measured="clean",
                rule=rules["decode"],
                detail=None,
            )
        )

    if ffprobe_detail is not None or probe is None:
        detail = ffprobe_detail or FFMPEG_REQUIRED
        checks.append(probe_error_check("container", "Container & codecs", rules["container"], detail))
        checks.append(probe_error_check("dimensions", "Dimensions", rules["dimensions"], detail))
        checks.append(probe_error_check("duration", "Duration", rules["duration"], detail))
        checks.append(probe_error_check("fps", "Frame rate", rules["fps"], detail))
        checks.append(probe_error_check("sample_rate", "Sample rate", rules["sample_rate"], detail))
    else:
        faststart = is_mp4_faststart(path)
        container_ok = (
            config.format_token in probe["format_name"].lower()
            and probe["video_codec"] == config.video_codec
            and probe["audio_codec"] == config.audio_codec
            and (faststart or not config.require_faststart)
        )
        checks.append(
            check_result(
                "container",
                "Container & codecs",
                passed=container_ok,
                measured={
                    "format": probe["format_name"],
                    "video": probe["video_codec"],
                    "audio": probe["audio_codec"],
                    "faststart": faststart,
                },
                rule=rules["container"],
                detail=None if container_ok else "Container/codec/faststart requirement not met",
            )
        )

        dims_ok = probe["width"] == config.width and probe["height"] == config.height
        checks.append(
            check_result(
                "dimensions",
                "Dimensions",
                passed=dims_ok,
                measured=f"{probe['width']}x{probe['height']}",
                rule=rules["dimensions"],
                detail=None if dims_ok else f"Expected {config.width}x{config.height}",
            )
        )

        duration = probe["duration_s"]
        if duration is None:
            # A successful probe with no duration is not a measured 0 seconds.
            checks.append(
                probe_error_check(
                    "duration",
                    "Duration",
                    rules["duration"],
                    "probe_error: duration missing or unparsable",
                )
            )
        else:
            duration_ok = config.min_duration_s <= duration <= config.max_duration_s
            checks.append(
                check_result(
                    "duration",
                    "Duration",
                    passed=duration_ok,
                    measured=round(duration, 2),
                    rule=rules["duration"],
                    detail=None
                    if duration_ok
                    else (
                        f"Duration {duration:.2f}s outside "
                        f"[{config.min_duration_s}, {config.max_duration_s}]"
                    ),
                )
            )

        r_fps = probe["r_fps"]
        avg_fps = probe["avg_fps"]
        if r_fps is None or avg_fps is None:
            checks.append(
                probe_error_check(
                    "fps",
                    "Frame rate",
                    rules["fps"],
                    "probe_error: frame rate missing or unparsable",
                )
            )
        else:
            fps_ok = config.fps_min <= r_fps <= config.fps_max and abs(r_fps - avg_fps) <= config.fps_delta
            checks.append(
                check_result(
                    "fps",
                    "Frame rate",
                    passed=fps_ok,
                    measured={"r_fps": r_fps, "avg_fps": avg_fps},
                    rule=rules["fps"],
                    detail=None if fps_ok else f"Frame rate outside {config.fps_min:g}..{config.fps_max:g} or variable",
                )
            )

        rate = probe.get("sample_rate")
        if not _has_audio(probe):
            checks.append(
                check_result(
                    "sample_rate",
                    "Sample rate",
                    passed=False,
                    measured=None,
                    rule=rules["sample_rate"],
                    detail=NO_AUDIO,
                )
            )
        elif rate is None:
            checks.append(
                check_result(
                    "sample_rate",
                    "Sample rate",
                    passed=False,
                    measured=None,
                    rule=rules["sample_rate"],
                    detail="sample rate missing",
                )
            )
        else:
            rate_ok = int(rate) == int(config.sample_rate)
            checks.append(
                check_result(
                    "sample_rate",
                    "Sample rate",
                    passed=rate_ok,
                    measured=int(rate),
                    rule=rules["sample_rate"],
                    detail=None if rate_ok else f"Sample rate {int(rate)} Hz != {int(config.sample_rate)} Hz",
                )
            )

    if loud_detail is not None or loud is None:
        checks.append(
            probe_error_check(
                "loudness",
                "Loudness (EBU R128)",
                rules["loudness"],
                loud_detail or FFMPEG_REQUIRED,
            )
        )
    else:
        lufs = float(loud["integrated_lufs"])
        true_peak = float(loud["true_peak_dbtp"])
        # ``-inf`` is a parsed measurement (digital silence). It is scored,
        # not treated as a parse failure. NaN fails both comparisons.
        loud_ok = (
            config.loudness_min_lufs <= lufs <= config.loudness_max_lufs
            and true_peak <= config.true_peak_max_dbtp
        )
        checks.append(
            check_result(
                "loudness",
                "Loudness (EBU R128)",
                passed=loud_ok,
                measured={"integrated_lufs": lufs, "true_peak_dbtp": true_peak},
                rule=rules["loudness"],
                detail=None if loud_ok else LOUDNESS_OUT_OF_RANGE,
            )
        )

    if config.silence_enabled:
        if silence_detail is not None or silences is None:
            checks.append(
                probe_error_check(
                    "silence",
                    "Silence gaps",
                    rules["silence"],
                    silence_detail or FFMPEG_REQUIRED,
                )
            )
        else:
            bad = [gap for gap in silences if gap["duration"] > config.silence_min_gap_s]
            silence_ok = len(bad) == 0
            max_gap = max((gap["duration"] for gap in silences), default=0.0)
            checks.append(
                check_result(
                    "silence",
                    "Silence gaps",
                    passed=silence_ok,
                    measured={"gaps": len(bad), "max_gap_s": round(max_gap, 3)},
                    rule=rules["silence"],
                    detail=None
                    if silence_ok
                    else f"Found {len(bad)} silence gap(s) > {_compact(config.silence_min_gap_s)} s",
                )
            )

    if black_detail is not None or blacks is None:
        checks.append(
            probe_error_check(
                "black_frames",
                "Black frames",
                rules["black_frames"],
                black_detail or FFMPEG_REQUIRED,
            )
        )
    else:
        black_ok = len(blacks) == 0
        checks.append(
            check_result(
                "black_frames",
                "Black frames",
                passed=black_ok,
                measured={"events": len(blacks)},
                rule=rules["black_frames"],
                detail=None if black_ok else f"Detected {len(blacks)} black interval(s)",
            )
        )

    if config.captions is not None:
        if ffprobe_detail is not None or probe is None:
            checks.append(
                probe_error_check(
                    "captions",
                    "Caption coverage",
                    rules["captions"],
                    ffprobe_detail or FFMPEG_REQUIRED,
                )
            )
        elif probe["duration_s"] is None:
            checks.append(
                probe_error_check(
                    "captions",
                    "Caption coverage",
                    rules["captions"],
                    "probe_error: duration missing or unparsable",
                )
            )
        else:
            duration = probe["duration_s"]
            ratio, count = subtitle_coverage_ratio(config.captions, duration)
            captions_ok = config.captions.is_file() and ratio >= config.captions_min_coverage
            minimum = int(round(config.captions_min_coverage * 100))
            checks.append(
                check_result(
                    "captions",
                    "Caption coverage",
                    passed=captions_ok,
                    measured={"coverage": ratio, "lines": count},
                    rule=rules["captions"],
                    detail=None if captions_ok else f"Subtitle coverage {ratio * 100:.0f}% (< {minimum}%)",
                )
            )

    return checks


def _run_extra(fn: CheckFn, path: Path, config: QCConfig) -> dict[str, Any]:
    name = getattr(fn, "id", getattr(fn, "__name__", "extra"))
    label = getattr(fn, "label", name)
    rule = getattr(fn, "description", "extra check")
    try:
        result = fn(path, config)
    except Exception as exc:  # noqa: BLE001 — one extra check must not abort the report
        return check_result(
            str(name),
            str(label),
            passed=False,
            measured=None,
            rule=str(rule),
            detail=f"{type(exc).__name__}: {exc}",
            outcome="ERROR",
        )
    if not isinstance(result, dict):
        return check_result(
            str(name),
            str(label),
            passed=False,
            measured=None,
            rule=str(rule),
            detail=f"extra check returned {type(result).__name__}",
            outcome="ERROR",
        )
    return dict(result)


def check(
    path: str | Path,
    config: QCConfig | None = None,
    *,
    extra_checks: Sequence[CheckFn] = (),
) -> Report:
    """Run fail-closed QC on ``path``.

    A probe that times out, exits non-zero, lacks a required Summary, or
    cannot be parsed becomes ERROR. A measurement outside its threshold is
    FAIL. ERROR outranks FAIL. ``passed`` is true only for an overall PASS.
    An exception in ``extra_checks`` is recorded and later checks still run.
    """
    media = Path(path)
    chosen = config if config is not None else QCConfig.short()
    if not media.is_file():
        checks = _file_missing_checks(media, chosen)
    else:
        checks = _run_builtin(media, chosen)
    for fn in extra_checks:
        checks.append(_run_extra(fn, media, chosen))
    return Report([with_outcome(item) for item in checks])
