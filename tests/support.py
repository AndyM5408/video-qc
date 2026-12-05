"""Fixtures and probe scripts shared by the unit tests."""

from __future__ import annotations

import json
import os
import shutil
import struct
import sys
from pathlib import Path

from video_qc.probe import ProbeResult

GOOD_SUMMARY = """\
[Parsed_ebur128_0 @ 0xabc] t: 0.0999792  TARGET:-23 LUFS    M: -20.0 S: -20.0     I: -20.0 LUFS       LRA:   0.0 LU  FTPK: -9.0 dBFS  TPK: -9.0 dBFS
Summary:

  Integrated loudness:
    I:         -14.0 LUFS
    Threshold: -24.0 LUFS

  Loudness range:
    LRA:         0.0 LU
    Threshold: -34.0 LUFS
    LRA low:   -14.0 LUFS
    LRA high:  -14.0 LUFS

  True peak:
    Peak:      -10.1 dBFS
"""

QUIET_SUMMARY = """\
Summary:

  Integrated loudness:
    I:         -30.0 LUFS
    Threshold: -40.0 LUFS

  True peak:
    Peak:      -20.0 dBFS
"""

INF_SUMMARY = """\
Summary:

  Integrated loudness:
    I:         -70.0 LUFS
    Threshold:   0.0 LUFS

  True peak:
    Peak:       -inf dBFS
"""

UNPARSED_SUMMARY = """\
Summary:

  Integrated loudness:
    I:         n/a LUFS

  True peak:
    Peak:      -- dBFS
"""

PARTIAL_SUMMARY = """\
Summary:

  Integrated loudness:
    I:         -14.0 LUFS

  True peak:
    Peak:      n/a dBFS
"""

PROGRESS_ONLY = (
    "[Parsed_ebur128_0 @ 0xabc] t: 1.0  I: -14.0 LUFS  TPK: -10.1 dBFS  Peak: -10.1 dBFS\n"
)

DBTP_SUMMARY = """\
Summary:
    I:         -13.5 LUFS
    Peak:      -2.5 dBTP
"""

SILENCE_GAP = (
    "[silencedetect @ 0x1] silence_start: 1.0\n"
    "[silencedetect @ 0x1] silence_end: 3.2 | silence_duration: 2.2\n"
)

BLACK_INTERVAL = "[blackdetect @ 0x1] black_start:0 black_end:3.9 black_duration:3.9\n"

CAPTIONS = Path(__file__).parent / "fixtures" / "captions.ass"


def box(box_type: bytes, payload: bytes = b"") -> bytes:
    return struct.pack(">I4s", 8 + len(payload), box_type) + payload


def faststart_bytes() -> bytes:
    return box(b"ftyp", b"isom" + b"\x00" * 8) + box(b"moov", b"\x00" * 4) + box(b"mdat", b"\x00" * 16)


def mdat_first_bytes() -> bytes:
    return box(b"ftyp", b"isom" + b"\x00" * 8) + box(b"mdat", b"\x00" * 16) + box(b"moov", b"\x00" * 4)


def probe_json(**overrides: object) -> str:
    video = {
        "codec_type": "video",
        "codec_name": overrides.get("video_codec", "h264"),
        "width": overrides.get("width", 1080),
        "height": overrides.get("height", 1920),
        "r_frame_rate": overrides.get("r_frame_rate", "30/1"),
        "avg_frame_rate": overrides.get("avg_frame_rate", "30/1"),
    }
    streams = [video]
    if overrides.get("audio", True):
        audio: dict[str, object] = {
            "codec_type": "audio",
            "codec_name": overrides.get("audio_codec", "aac"),
        }
        if "sample_rate" in overrides and overrides["sample_rate"] is None:
            pass
        else:
            audio["sample_rate"] = str(overrides.get("sample_rate", 48000))
        streams.append(audio)
    payload: dict[str, object] = {
        "format": {
            "format_name": overrides.get("format_name", "mov,mp4,m4a,3gp,3g2,mj2"),
            "duration": overrides.get("duration", "4.0"),
        },
        "streams": streams,
    }
    if overrides.get("omit_duration"):
        del payload["format"]["duration"]  # type: ignore[attr-defined]
    return json.dumps(payload)


class ScriptedProbes:
    """Dispatch ``run_probe`` by argv so each failure can be injected alone."""

    def __init__(self, ffprobe_stdout: str | None = None) -> None:
        self.ffprobe = ProbeResult(rc=0, stdout=ffprobe_stdout or probe_json(), stderr="")
        self.decode = ProbeResult(rc=0, stdout="", stderr="")
        self.loud = ProbeResult(rc=0, stdout="", stderr=GOOD_SUMMARY)
        self.silence = ProbeResult(rc=0, stdout="", stderr="")
        self.black = ProbeResult(rc=0, stdout="", stderr="")
        self.calls: list[tuple[list[str], float]] = []

    def __call__(self, argv: list[str], *, timeout: float) -> ProbeResult:
        recorded = list(argv)
        self.calls.append((recorded, timeout))
        blob = " ".join(recorded)
        name = Path(recorded[0]).name
        if name.startswith("ffprobe") or name == "ffprobe":
            return self.ffprobe
        if "-xerror" in recorded:
            return self.decode
        if "ebur128" in blob:
            return self.loud
        if "silencedetect" in blob:
            return self.silence
        if "blackdetect" in blob:
            return self.black
        raise AssertionError(f"unexpected probe argv: {recorded}")


def install(monkeypatch, script: ScriptedProbes, directory: Path, *, faststart: bool = True) -> Path:
    path = directory / "clip.mp4"
    path.write_bytes(faststart_bytes() if faststart else mdat_first_bytes())
    monkeypatch.setattr("video_qc.run.find_binary", lambda names: names[0])
    monkeypatch.setattr("video_qc.run.run_probe", script)
    return path


def video_qc_exe() -> str:
    """Return the installed ``video-qc`` console script.

    ``PATH`` is searched first. The interpreter's own bin directory is next,
    without resolving symlinks: on Debian a venv ``python`` points at the
    system interpreter, and ``Path.resolve()`` would look next to that binary
    instead of in the venv. ``sys.prefix / bin`` is the same venv directory.
    """
    found = shutil.which("video-qc")
    if found:
        return found
    bin_dirs: list[str] = []
    for directory in (
        Path(sys.executable).parent,
        Path(sys.prefix) / "bin",
        Path.home() / ".local" / "bin",
    ):
        text = str(directory)
        if text not in bin_dirs:
            bin_dirs.append(text)
    found = shutil.which("video-qc", path=os.pathsep.join(bin_dirs))
    if found:
        return found
    raise AssertionError("video-qc entry point is not installed; pip install -e .")


def by_id(report, check_id: str) -> dict:
    matches = [item for item in report.checks if item["id"] == check_id]
    assert len(matches) == 1, report.to_dict()
    return matches[0]
