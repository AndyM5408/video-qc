"""run_probe turns timeouts and OS errors into results, and keeps stderr tails short."""

from __future__ import annotations

import sys

from video_qc.probe import ProbeResult, probe_error_detail, probe_failed, run_probe


def test_nonzero_exit_is_a_failed_probe():
    result = run_probe(
        [sys.executable, "-c", "import sys; sys.stderr.write('bad egg\\n'); sys.exit(3)"],
        timeout=5,
    )
    assert result.rc == 3
    assert result.error is None
    assert "bad egg" in result.stderr
    assert probe_failed(result) is True
    detail = probe_error_detail(result)
    assert detail.startswith("probe_error: rc=3 ")
    assert "bad egg" in detail


def test_timeout_does_not_raise():
    result = run_probe(
        [sys.executable, "-c", "import time; time.sleep(5)"],
        timeout=0.2,
    )
    assert result.error == "timeout"
    assert result.rc is None
    assert probe_failed(result) is True
    assert probe_error_detail(result).startswith("probe_error: rc=timeout")


def test_oserror_does_not_raise():
    result = run_probe(["/nonexistent/video-qc-bin-missing"], timeout=2)
    assert result.error == "oserror"
    assert result.rc is None
    assert probe_failed(result) is True
    detail = probe_error_detail(result)
    assert detail.startswith("probe_error: rc=oserror ")
    assert "video-qc-bin-missing" in detail


def test_stderr_tail_keeps_the_last_lines_and_300_chars():
    lines = [f"LINE-{i:02d} " + ("x" * 80) for i in range(40)]
    result = ProbeResult(rc=1, stdout="", stderr="\n".join(lines))
    detail = probe_error_detail(result)
    assert detail.startswith("probe_error: rc=1 ")
    tail = detail.removeprefix("probe_error: rc=1 ")
    assert len(tail) <= 300
    assert "LINE-39" in tail
    assert "LINE-00" not in tail
    assert "LINE-10" not in tail


def test_note_is_kept_when_stderr_is_empty():
    result = ProbeResult(rc=0, stdout="", stderr="   \n")
    assert probe_error_detail(result, note="unparseable") == "probe_error: rc=0 unparseable"
