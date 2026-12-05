"""Pure parsers for ffprobe JSON, ebur128, silencedetect, blackdetect, and captions."""

from __future__ import annotations

import json
import re
import struct
from pathlib import Path
from typing import Any

# Digits, or the non-finite token FFmpeg prints for digital silence (``-inf``).
_MEASURE = r"[+-]?(?:inf|\d+(?:\.\d+)?)"


def _parse_ratio(rate_str: str | None) -> float | None:
    if not rate_str or "/" not in rate_str:
        try:
            return float(rate_str) if rate_str else None
        except ValueError:
            return None
    num_s, _, den_s = rate_str.partition("/")
    try:
        num = float(num_s)
        den = float(den_s)
        return round(num / den, 3) if den else None
    except ValueError:
        return None


def _optional_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    return int(float(value))


def parse_ffprobe_json(raw: str) -> dict[str, Any]:
    """Pull container, picture, and audio facts out of ``ffprobe -print_format json``."""
    data = json.loads(raw)
    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    r_fps = _parse_ratio(v_stream.get("r_frame_rate") if v_stream else None)
    avg_fps = _parse_ratio(v_stream.get("avg_frame_rate") if v_stream else None)
    duration = fmt.get("duration")
    return {
        "format_name": str(fmt.get("format_name") or ""),
        "duration_s": float(duration) if duration is not None else None,
        "video_codec": v_stream.get("codec_name") if v_stream else None,
        "width": _optional_int(v_stream.get("width")) if v_stream else None,
        "height": _optional_int(v_stream.get("height")) if v_stream else None,
        "r_fps": r_fps,
        "avg_fps": avg_fps,
        "audio_codec": a_stream.get("codec_name") if a_stream else None,
        "sample_rate": _optional_int(a_stream.get("sample_rate")) if a_stream else None,
    }


def is_mp4_faststart(path: Path) -> bool:
    """Return True when the MP4 ``moov`` atom appears before ``mdat``.

    A read error, a truncated box, or a file that is not a box sequence is
    False. Callers that could not probe the file should not treat that False
    as a measured faststart failure.
    """
    try:
        with path.open("rb") as handle:
            size = path.stat().st_size
            pos = 0
            moov_pos: int | None = None
            mdat_pos: int | None = None
            while pos + 8 <= size:
                handle.seek(pos)
                header = handle.read(8)
                if len(header) < 8:
                    break
                box_size, box_type = struct.unpack(">I4s", header)
                if box_type == b"moov" and moov_pos is None:
                    moov_pos = pos
                elif box_type == b"mdat" and mdat_pos is None:
                    mdat_pos = pos
                if moov_pos is not None and mdat_pos is not None:
                    return moov_pos < mdat_pos
                if box_size == 1:
                    ext = handle.read(8)
                    if len(ext) < 8:
                        break
                    box_size = struct.unpack(">Q", ext)[0]
                elif box_size == 0:
                    break
                if box_size < 8:
                    break
                pos += box_size
            return moov_pos is not None and (mdat_pos is None or moov_pos < mdat_pos)
    except OSError:
        return False


def parse_ebur128(stderr: str) -> dict[str, float | None]:
    """Parse integrated loudness (LUFS) and true peak (dBTP) from an ebur128 log.

    Only the text after the last ``Summary:`` token is read, so progress-line
    ``I:`` / ``TPK:`` values cannot satisfy the parse. ``-inf`` is a real
    measurement (digital silence) and is returned as a non-finite float.
    Unrecognized text leaves the corresponding field as None.
    """
    summary_idx = stderr.rfind("Summary:")
    tail = stderr[summary_idx:] if summary_idx != -1 else stderr
    i_match = re.search(rf"\bI:\s*({_MEASURE})\s*LUFS", tail)
    # FFmpeg 6 prints ``dBFS``. Some builds label the same value ``dBTP``.
    tp_match = re.search(rf"(?:Peak|True peak):\s*({_MEASURE})\s*dB(?:FS|TP)", tail)
    return {
        "integrated_lufs": float(i_match.group(1)) if i_match else None,
        "true_peak_dbtp": float(tp_match.group(1)) if tp_match else None,
    }


def parse_silencedetect(stderr: str) -> list[dict[str, float]]:
    """Return silence gaps that have both a start and an end."""
    gaps: list[dict[str, float]] = []
    current_start: float | None = None
    for line in stderr.splitlines():
        start_match = re.search(r"silence_start:\s*(-?\d+(?:\.\d+)?)", line)
        if start_match:
            current_start = float(start_match.group(1))
        end_match = re.search(
            r"silence_end:\s*(-?\d+(?:\.\d+)?)\s*\|\s*silence_duration:\s*(-?\d+(?:\.\d+)?)",
            line,
        )
        if end_match:
            end = float(end_match.group(1))
            duration = float(end_match.group(2))
            start = current_start if current_start is not None else max(0.0, end - duration)
            gaps.append({"start": start, "end": end, "duration": duration})
            current_start = None
    return gaps


def parse_blackdetect(stderr: str) -> list[dict[str, float]]:
    """Return black intervals reported by the ``blackdetect`` filter."""
    events: list[dict[str, float]] = []
    for line in stderr.splitlines():
        match = re.search(
            r"black_start:(-?\d+(?:\.\d+)?)\s+black_end:(-?\d+(?:\.\d+)?)\s+black_duration:(-?\d+(?:\.\d+)?)",
            line,
        )
        if match:
            events.append(
                {
                    "start": float(match.group(1)),
                    "end": float(match.group(2)),
                    "duration": float(match.group(3)),
                }
            )
    return events


def _ass_time_to_s(timestamp: str) -> float:
    parts = timestamp.strip().split(":")
    if len(parts) != 3:
        return 0.0
    try:
        hours, minutes, seconds = int(parts[0]), int(parts[1]), float(parts[2])
    except ValueError:
        return 0.0
    return hours * 3600 + minutes * 60 + seconds


def subtitle_coverage_ratio(sub_path: Path, duration_s: float) -> tuple[float, int]:
    """Return ``(coverage, dialogue_count)`` for an Advanced SubStation Alpha file.

    Overlapping cues are merged. A missing file or a non-positive duration
    yields ``(0.0, 0)``.
    """
    if not sub_path.is_file() or duration_s <= 0:
        return 0.0, 0
    intervals: list[tuple[float, float]] = []
    for line in sub_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith("Dialogue:"):
            continue
        fields = line.split(",", 9)
        if len(fields) >= 10 and fields[9].strip():
            start = _ass_time_to_s(fields[1])
            end = _ass_time_to_s(fields[2])
            if end > start:
                intervals.append((max(0.0, start), min(duration_s, end)))
    if not intervals:
        return 0.0, 0
    intervals.sort()
    merged: list[tuple[float, float]] = []
    for start, end in intervals:
        if not merged or start > merged[-1][1]:
            merged.append((start, end))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
    covered = sum(end - start for start, end in merged)
    return round(min(1.0, covered / duration_s), 3), len(intervals)
