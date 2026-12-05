"""CLI exit codes and JSON shape."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import support
from support import QUIET_SUMMARY, ScriptedProbes, install, video_qc_exe
from video_qc.cli import main
from video_qc.probe import ProbeResult


def test_json_shape_and_pass_exit_code(monkeypatch, tmp_path: Path, capsys):
    path = install(monkeypatch, ScriptedProbes(), tmp_path)
    rc = main(["check", str(path), "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert set(data) == {"passed", "outcome", "checks"}
    assert data["passed"] is True
    assert data["outcome"] == "PASS"
    assert data["checks"]
    for item in data["checks"]:
        assert set(item) == {"id", "label", "passed", "outcome", "measured", "rule", "detail"}


def test_human_table_and_fail_exit_code(monkeypatch, tmp_path: Path, capsys):
    script = ScriptedProbes()
    script.loud = ProbeResult(rc=0, stdout="", stderr=QUIET_SUMMARY)
    path = install(monkeypatch, script, tmp_path)
    rc = main(["check", str(path)])
    assert rc == 1
    out = capsys.readouterr().out
    assert "loudness" in out
    assert "FAIL" in out
    assert "overall: FAIL" in out
    assert "out of range" in out


def test_error_exit_code(monkeypatch, tmp_path: Path, capsys):
    script = ScriptedProbes()
    script.decode = ProbeResult(rc=183, stdout="", stderr="Invalid data found when processing input\n")
    path = install(monkeypatch, script, tmp_path)
    rc = main(["check", str(path), "--json"])
    assert rc == 2
    data = json.loads(capsys.readouterr().out)
    assert data["outcome"] == "ERROR"
    assert data["passed"] is False


def test_missing_file_exits_2(tmp_path: Path, capsys):
    rc = main(["check", str(tmp_path / "missing.mp4"), "--json"])
    assert rc == 2
    data = json.loads(capsys.readouterr().out)
    assert data["outcome"] == "ERROR"
    assert data["passed"] is False
    assert any("file not found" in (item["detail"] or "") for item in data["checks"])


def test_missing_ffmpeg_exits_2(monkeypatch, tmp_path: Path, capsys):
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"bytes")
    monkeypatch.setattr("video_qc.run.find_binary", lambda names: None)
    rc = main(["check", str(path)])
    assert rc == 2
    out = capsys.readouterr().out
    assert "overall: ERROR" in out
    assert "ffprobe and ffmpeg are required" in out


def test_profile_flags_override_defaults(monkeypatch, tmp_path: Path, capsys):
    seen: dict = {}

    def fake(path, config=None, extra_checks=()):
        seen["config"] = config
        seen["path"] = Path(path)
        from video_qc import Report
        from video_qc.report import check_result

        return Report(
            [
                check_result(
                    "decode",
                    "Decode integrity",
                    passed=True,
                    measured="clean",
                    rule="decode",
                    detail=None,
                )
            ]
        )

    monkeypatch.setattr("video_qc.cli.check", fake)
    rc = main(
        [
            "check",
            "clip.mp4",
            "--profile",
            "landscape",
            "--width",
            "640",
            "--height",
            "360",
            "--min-duration",
            "1",
            "--max-duration",
            "9",
            "--sample-rate",
            "44100",
            "--captions",
            "caps.ass",
            "--json",
        ]
    )
    assert rc == 0
    config = seen["config"]
    assert config.profile_name == "landscape"
    assert config.width == 640
    assert config.height == 360
    assert config.min_duration_s == 1.0
    assert config.max_duration_s == 9.0
    assert config.sample_rate == 44100
    assert config.captions == Path("caps.ass")
    data = json.loads(capsys.readouterr().out)
    assert data["outcome"] == "PASS"


def test_module_and_console_script_missing_file(tmp_path: Path):
    missing = tmp_path / "missing.mp4"
    env = dict(getattr(os, "environ"))
    root = Path(__file__).resolve().parents[1]
    env["PYTHONPATH"] = str(root / "src") + os.pathsep + env.get("PYTHONPATH", "")
    module = subprocess.run(
        [sys.executable, "-m", "video_qc", "check", str(missing), "--json"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert module.returncode == 2, module.stderr
    payload = json.loads(module.stdout)
    assert payload["outcome"] == "ERROR"
    assert payload["passed"] is False

    exe = video_qc_exe()
    script = subprocess.run(
        [exe, "check", str(missing), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert script.returncode == 2, script.stderr
    assert json.loads(script.stdout)["outcome"] == "ERROR"

    help_run = subprocess.run([exe, "--help"], capture_output=True, text=True, check=False)
    assert help_run.returncode == 0
    assert "check" in help_run.stdout


def test_video_qc_exe_stays_in_the_venv_when_python_is_a_symlink(monkeypatch, tmp_path: Path):
    """Debian venvs symlink bin/python at the system interpreter.

    Resolving that symlink would search /usr/bin and miss the console script
    when the venv bin directory is not on PATH.
    """
    venv = tmp_path / "venv"
    venv_bin = venv / "bin"
    system_bin = tmp_path / "usr" / "bin"
    venv_bin.mkdir(parents=True)
    system_bin.mkdir(parents=True)
    system_python = system_bin / "python3"
    system_python.write_text("", encoding="utf-8")
    interpreter = venv_bin / "python"
    interpreter.symlink_to(system_python)
    script = venv_bin / "video-qc"
    script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    script.chmod(0o755)

    def which(name: str, path: str | None = None) -> str | None:
        if name != "video-qc" or path is None:
            return None
        for directory in path.split(os.pathsep):
            candidate = Path(directory) / name
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
        return None

    monkeypatch.setattr(support.shutil, "which", which)
    monkeypatch.setattr(support.sys, "executable", str(interpreter))
    monkeypatch.setattr(support.sys, "prefix", str(venv))
    assert Path(interpreter).resolve().parent == system_bin
    assert video_qc_exe() == str(script)
