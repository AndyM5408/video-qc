"""Parser fixtures shaped like real ffprobe / ffmpeg logs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from support import (
    CAPTIONS,
    DBTP_SUMMARY,
    GOOD_SUMMARY,
    INF_SUMMARY,
    PROGRESS_ONLY,
    UNPARSED_SUMMARY,
)
from video_qc import (
    parse_blackdetect,
    parse_ebur128,
    parse_ffprobe_json,
    parse_silencedetect,
    subtitle_coverage_ratio,
)

FFPROBE = {
    "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "4.000000"},
    "streams": [
        {
            "codec_type": "video",
            "codec_name": "h264",
            "width": 1080,
            "height": 1920,
            "r_frame_rate": "30/1",
            "avg_frame_rate": "30000/1001",
        },
        {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000"},
    ],
}


def test_parse_ffprobe_json_on_recorded_output():
    parsed = parse_ffprobe_json(json.dumps(FFPROBE))
    assert parsed["format_name"] == "mov,mp4,m4a,3gp,3g2,mj2"
    assert parsed["duration_s"] == 4.0
    assert parsed["video_codec"] == "h264"
    assert parsed["width"] == 1080
    assert parsed["height"] == 1920
    assert parsed["r_fps"] == 30.0
    assert parsed["avg_fps"] == 29.97
    assert parsed["audio_codec"] == "aac"
    assert parsed["sample_rate"] == 48000


def test_parse_ffprobe_json_without_streams():
    parsed = parse_ffprobe_json("{}")
    assert parsed["video_codec"] is None
    assert parsed["audio_codec"] is None
    assert parsed["sample_rate"] is None
    assert parsed["duration_s"] is None
    assert parsed["r_fps"] is None


def test_parse_ratio_rejects_garbage():
    parsed = parse_ffprobe_json(
        json.dumps(
            {
                "streams": [
                    {
                        "codec_type": "video",
                        "codec_name": "h264",
                        "width": "1920",
                        "height": "1080.0",
                        "r_frame_rate": "nope",
                        "avg_frame_rate": "0/0",
                    }
                ]
            }
        )
    )
    assert parsed["width"] == 1920
    assert parsed["height"] == 1080
    assert parsed["r_fps"] is None
    assert parsed["avg_fps"] is None


def test_parse_ebur128_uses_summary_not_progress_log():
    parsed = parse_ebur128(GOOD_SUMMARY)
    assert parsed["integrated_lufs"] == -14.0
    assert parsed["true_peak_dbtp"] == -10.1


def test_parse_ebur128_progress_alone_has_no_summary_section():
    # The function still scans the buffer when Summary is absent. Callers must
    # refuse to score that result. This test only locks the numeric parse.
    parsed = parse_ebur128(PROGRESS_ONLY)
    assert parsed["integrated_lufs"] == -14.0
    assert parsed["true_peak_dbtp"] == -10.1


def test_parse_ebur128_inf_peak_and_dbtp_unit():
    parsed = parse_ebur128(INF_SUMMARY)
    assert parsed["integrated_lufs"] == -70.0
    assert parsed["true_peak_dbtp"] == float("-inf")
    parsed = parse_ebur128(DBTP_SUMMARY)
    assert parsed["integrated_lufs"] == -13.5
    assert parsed["true_peak_dbtp"] == -2.5


def test_parse_ebur128_unparseable_summary_fields():
    parsed = parse_ebur128(UNPARSED_SUMMARY)
    assert parsed["integrated_lufs"] is None
    assert parsed["true_peak_dbtp"] is None


def test_parse_silencedetect_and_blackdetect():
    gaps = parse_silencedetect(
        "noise\n"
        "[silencedetect @ 0x1] silence_start: 1.00267\n"
        "[silencedetect @ 0x1] silence_end: 3.22133 | silence_duration: 2.21867\n"
    )
    assert len(gaps) == 1
    assert gaps[0]["start"] == pytest.approx(1.00267)
    assert gaps[0]["duration"] == pytest.approx(2.21867)

    open_only = parse_silencedetect("silence_start: 0\n")
    assert open_only == []

    events = parse_blackdetect(
        "[blackdetect @ 0x1] black_start:0 black_end:3.96667 black_duration:3.96667\n"
    )
    assert len(events) == 1
    assert events[0]["duration"] == pytest.approx(3.96667)
    assert events[0]["start"] == 0.0


def test_subtitle_coverage_merges_overlap_and_ignores_blank_cues():
    ratio, count = subtitle_coverage_ratio(CAPTIONS, 10.0)
    assert count == 2
    assert ratio == 0.95


def test_subtitle_coverage_missing_file_or_zero_duration(tmp_path: Path):
    assert subtitle_coverage_ratio(tmp_path / "missing.ass", 10.0) == (0.0, 0)
    assert subtitle_coverage_ratio(CAPTIONS, 0.0) == (0.0, 0)


def test_subtitle_coverage_low_ratio(tmp_path: Path):
    path = tmp_path / "short.ass"
    path.write_text(
        "[Events]\n"
        "Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,Hello\n",
        encoding="utf-8",
    )
    ratio, count = subtitle_coverage_ratio(path, 10.0)
    assert count == 1
    assert ratio == 0.1
