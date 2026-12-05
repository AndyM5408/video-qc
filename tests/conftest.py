"""Shared fixtures. Integration tests skip only when FFmpeg is actually absent."""

from __future__ import annotations

import os

import pytest

from video_qc import find_binary


@pytest.fixture(scope="session")
def ffmpeg_required() -> tuple[str, str]:
    ffmpeg = find_binary(("ffmpeg",))
    ffprobe = find_binary(("ffprobe",))
    if ffmpeg and ffprobe:
        return ffmpeg, ffprobe
    message = f"ffmpeg and ffprobe must be on PATH (ffmpeg={ffmpeg!r}, ffprobe={ffprobe!r})"
    if os.getenv("VIDEO_QC_REQUIRE_FFMPEG") == "1":
        pytest.fail(message)
    pytest.skip(message)
