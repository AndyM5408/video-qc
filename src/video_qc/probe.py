"""Run ffprobe and ffmpeg probes without letting a bad process become a pass."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from dataclasses import dataclass

_STDERR_TAIL_CHARS = 300
_STDERR_TAIL_LINES = 4

# Phrases FFmpeg uses when an audio filter is pointed at a video-only input.
_NO_AUDIO_MARKERS = (
    "matches no streams",
    "no audio stream",
    "does not contain any stream",
    "output file does not contain any stream",
)


@dataclass(frozen=True)
class ProbeResult:
    """A finished probe, or an error result when the process timed out or could not start."""

    rc: int | None
    stdout: str
    stderr: str
    error: str | None = None


def _as_text(data: str | bytes | None) -> str:
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return data


def _stderr_tail(stderr: str, *, limit: int = _STDERR_TAIL_CHARS, max_lines: int = _STDERR_TAIL_LINES) -> str:
    """Keep the last few non-empty lines, then the last ``limit`` characters."""
    lines = [line.strip() for line in (stderr or "").splitlines() if line.strip()]
    text = " | ".join(lines[-max_lines:])
    if len(text) > limit:
        text = text[-limit:]
    return text


def stderr_says_no_audio(stderr: str) -> bool:
    """True when FFmpeg's own message says the input has no audio stream."""
    lowered = (stderr or "").lower()
    return any(marker in lowered for marker in _NO_AUDIO_MARKERS)


def run_probe(argv: Sequence[str], *, timeout: float) -> ProbeResult:
    """Run a probe and return rc, stdout, and stderr.

    ``TimeoutExpired`` and ``OSError`` become an error result. They do not propagate.
    """
    try:
        proc = subprocess.run(
            list(argv),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        return ProbeResult(
            rc=None,
            stdout=_as_text(exc.stdout),
            stderr=_as_text(exc.stderr),
            error="timeout",
        )
    except OSError as exc:
        return ProbeResult(rc=None, stdout="", stderr=str(exc), error="oserror")
    return ProbeResult(rc=proc.returncode, stdout=proc.stdout or "", stderr=proc.stderr or "")


def probe_failed(result: ProbeResult) -> bool:
    """True when the process did not exit 0, timed out, or could not be started."""
    return result.error is not None or result.rc != 0


def probe_error_detail(result: ProbeResult, *, note: str | None = None) -> str:
    """Format ``probe_error: rc=<n> <short stderr tail>`` for a probe that cannot be trusted."""
    if result.error == "timeout":
        rc: object = "timeout"
    elif result.error == "oserror":
        rc = "oserror"
    else:
        rc = result.rc
    tail = _stderr_tail(result.stderr)
    if note and (not tail or note not in tail):
        tail = f"{note}: {tail}" if tail else note
    if tail:
        return f"probe_error: rc={rc} {tail}"
    return f"probe_error: rc={rc}"
