"""Sample rate is PASS at 48000, FAIL at another rate, ERROR when ffprobe fails."""

from __future__ import annotations

from pathlib import Path

from support import ScriptedProbes, by_id, install, probe_json
from video_qc import QCConfig, check
from video_qc.probe import ProbeResult


def _rate(monkeypatch, tmp_path: Path, sample_rate: int | None, *, audio: bool = True):
    script = ScriptedProbes(ffprobe_stdout=probe_json(sample_rate=sample_rate, audio=audio))
    report = check(install(monkeypatch, script, tmp_path))
    return by_id(report, "sample_rate"), report


def test_sample_rate_48000_passes(monkeypatch, tmp_path: Path):
    item, report = _rate(monkeypatch, tmp_path, 48000)
    assert item["outcome"] == "PASS"
    assert item["passed"] is True
    assert item["measured"] == 48000
    assert item["detail"] is None
    assert report.outcome == "PASS"


def test_sample_rate_44100_fails(monkeypatch, tmp_path: Path):
    item, report = _rate(monkeypatch, tmp_path, 44100)
    assert item["outcome"] == "FAIL"
    assert item["passed"] is False
    assert item["measured"] == 44100
    assert item["detail"] == "Sample rate 44100 Hz != 48000 Hz"
    assert report.outcome == "FAIL"
    assert report.passed is False


def test_sample_rate_24000_fails(monkeypatch, tmp_path: Path):
    item, report = _rate(monkeypatch, tmp_path, 24000)
    assert item["outcome"] == "FAIL"
    assert item["measured"] == 24000
    assert "24000" in item["detail"]
    assert report.outcome == "FAIL"


def test_sample_rate_respects_configured_expectation(monkeypatch, tmp_path: Path):
    script = ScriptedProbes(ffprobe_stdout=probe_json(sample_rate=44100))
    report = check(install(monkeypatch, script, tmp_path), QCConfig.short(sample_rate=44100))
    assert by_id(report, "sample_rate")["outcome"] == "PASS"
    assert by_id(report, "sample_rate")["measured"] == 44100


def test_sample_rate_is_error_when_ffprobe_fails(monkeypatch, tmp_path: Path):
    script = ScriptedProbes()
    script.ffprobe = ProbeResult(rc=1, stdout="", stderr="probe boom")
    report = check(install(monkeypatch, script, tmp_path))
    item = by_id(report, "sample_rate")
    assert item["outcome"] == "ERROR"
    assert item["passed"] is False
    assert item["measured"] is None
    assert item["detail"].startswith("probe_error: rc=1 ")
    assert "48000 Hz !=" not in item["detail"]
    assert report.outcome == "ERROR"


def test_sample_rate_is_error_when_ffprobe_json_is_unparseable(monkeypatch, tmp_path: Path):
    script = ScriptedProbes()
    script.ffprobe = ProbeResult(rc=0, stdout="not-json", stderr="")
    report = check(install(monkeypatch, script, tmp_path))
    item = by_id(report, "sample_rate")
    assert item["outcome"] == "ERROR"
    assert item["measured"] is None
    assert "unparseable" in item["detail"]


def test_audio_codec_without_a_rate_is_fail(monkeypatch, tmp_path: Path):
    item, report = _rate(monkeypatch, tmp_path, None)
    assert item["outcome"] == "FAIL"
    assert item["detail"] == "sample rate missing"
    assert item["measured"] is None
    assert report.outcome == "FAIL"
