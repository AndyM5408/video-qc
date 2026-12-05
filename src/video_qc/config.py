"""Thresholds for one QC run."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class QCConfig:
    """Picture, signal, and probe settings.

    ``short`` is 1080×1920 and 3–60 seconds. ``landscape`` is 1920×1080 and
    3–3600 seconds. The numeric defaults are the short-form thresholds used
    in Andy's studio. Every field can be replaced.
    """

    width: int = 1080
    height: int = 1920
    fps_min: float = 24.0
    fps_max: float = 60.0
    fps_delta: float = 0.5
    min_duration_s: float = 3.0
    max_duration_s: float = 60.0
    format_token: str = "mp4"
    video_codec: str = "h264"
    audio_codec: str = "aac"
    require_faststart: bool = True
    loudness_min_lufs: float = -16.0
    loudness_max_lufs: float = -12.0
    true_peak_max_dbtp: float = -1.0
    silence_enabled: bool = True
    silence_noise_db: float = -50.0
    silence_min_gap_s: float = 1.5
    black_min_interval_s: float = 0.5
    sample_rate: int = 48000
    captions: Path | None = None
    captions_min_coverage: float = 0.90
    ffprobe_timeout_s: float = 30.0
    ffmpeg_timeout_s: float = 60.0
    profile_name: str = "short"

    def __post_init__(self) -> None:
        if isinstance(self.captions, str):
            object.__setattr__(self, "captions", Path(self.captions))

    @classmethod
    def short(cls, **overrides: Any) -> QCConfig:
        """Portrait short-form defaults, with any field overridden."""
        return cls(profile_name="short", **overrides)

    @classmethod
    def landscape(cls, **overrides: Any) -> QCConfig:
        """Landscape defaults (1920×1080, up to one hour), with any field overridden."""
        values: dict[str, Any] = {
            "width": 1920,
            "height": 1080,
            "min_duration_s": 3.0,
            "max_duration_s": 3600.0,
            "profile_name": "landscape",
        }
        values.update(overrides)
        return cls(**values)
