"""Fail-closed scoring: bad probes are ERROR, out-of-range measurements stay FAIL."""

from __future__ import annotations

from pathlib import Path

from support import (
    BLACK_INTERVAL,
    CAPTIONS,
    GOOD_SUMMARY,
    INF_SUMMARY,
    PARTIAL_SUMMARY,
    PROGRESS_ONLY,
    QUIET_SUMMARY,
    SILENCE_GAP,
    UNPARSED_SUMMARY,
    ScriptedProbes,
    by_id,
    install,
    probe_json,
)
from video_qc import QCConfig, check
from video_qc.probe import ProbeResult
from video_qc.run import FFMPEG_REQUIRED, NO_AUDIO, SUMMARY_UNPARSED


def test_clean_probes_pass_and_keep_summary_measurements(monkeypatch, tmp_path: Path):
    script = ScriptedProbes()
    path = install(monkeypatch, script, tmp_path)
    report = check(path)
    assert report.outcome == "PASS"
    assert report.passed is True
    loud = by_id(report, "loudness")
    assert loud["outcome"] == "PASS"
    assert loud["measured"]["integrated_lufs"] == -14.0
    assert loud["measured"]["true_peak_dbtp"] == -10.1
    assert by_id(report, "container")["measured"]["faststart"] is True
    assert by_id(report, "decode")["measured"] == "clean"
    assert by_id(report, "sample_rate")["measured"] == 48000
    assert "captions" not in {item["id"] for item in report.checks}
    joined = [" ".join(argv) for argv, _timeout in script.calls]
    assert any("ebur128=peak=true" in item for item in joined)
    assert any("silencedetect=n=-50dB:d=1.5" in item for item in joined)
    assert any("blackdetect=d=0.5" in item for item in joined)
    assert any("-xerror" in item for item in joined)
    for argv, timeout in script.calls:
        if Path(argv[0]).name.startswith("ffprobe"):
            assert timeout == 30
        else:
            assert timeout == 60


def test_progress_log_without_summary_is_error(monkeypatch, tmp_path: Path):
    script = ScriptedProbes()
    script.loud = ProbeResult(rc=0, stdout="", stderr=PROGRESS_ONLY)
    path = install(monkeypatch, script, tmp_path)
    report = check(path)
    loud = by_id(report, "loudness")
    assert loud["outcome"] == "ERROR"
    assert loud["passed"] is False
    assert loud["measured"] is None
    assert "missing Summary" in loud["detail"]
    assert "out of range" not in loud["detail"]
    assert by_id(report, "container")["outcome"] == "PASS"
    assert report.outcome == "ERROR"
    assert report.passed is False


def test_unparseable_summary_is_error_not_out_of_range(monkeypatch, tmp_path: Path):
    script = ScriptedProbes()
    script.loud = ProbeResult(rc=0, stdout="", stderr=UNPARSED_SUMMARY)
    report = check(install(monkeypatch, script, tmp_path))
    loud = by_id(report, "loudness")
    assert loud["outcome"] == "ERROR"
    assert loud["measured"] is None
    assert loud["detail"] == SUMMARY_UNPARSED
    assert "out of range" not in loud["detail"]

    script.loud = ProbeResult(rc=0, stdout="", stderr=PARTIAL_SUMMARY)
    report = check(install(monkeypatch, script, tmp_path))
    loud = by_id(report, "loudness")
    assert loud["outcome"] == "ERROR"
    assert loud["measured"] is None
    assert "out of range" not in (loud["detail"] or "")


def test_parsed_inf_peak_is_scored_as_a_measurement(monkeypatch, tmp_path: Path):
    script = ScriptedProbes()
    script.loud = ProbeResult(rc=0, stdout="", stderr=INF_SUMMARY)
    report = check(install(monkeypatch, script, tmp_path))
    loud = by_id(report, "loudness")
    assert loud["outcome"] == "FAIL"
    assert loud["detail"] == "Integrated loudness or true peak out of range"
    assert loud["measured"]["integrated_lufs"] == -70.0
    assert loud["measured"]["true_peak_dbtp"] == "-inf"
    assert report.outcome == "FAIL"


def test_quiet_loudness_silence_and_black_stay_fail(monkeypatch, tmp_path: Path):
    script = ScriptedProbes()
    script.loud = ProbeResult(rc=0, stdout="", stderr=QUIET_SUMMARY)
    script.silence = ProbeResult(rc=0, stdout="", stderr=SILENCE_GAP)
    script.black = ProbeResult(rc=0, stdout="", stderr=BLACK_INTERVAL)
    report = check(install(monkeypatch, script, tmp_path))
    loud = by_id(report, "loudness")
    silence = by_id(report, "silence")
    black = by_id(report, "black_frames")
    assert loud["outcome"] == "FAIL"
    assert loud["measured"]["integrated_lufs"] == -30.0
    assert "out of range" in loud["detail"]
    assert silence["outcome"] == "FAIL"
    assert silence["measured"]["gaps"] == 1
    assert silence["measured"]["max_gap_s"] == 2.2
    assert black["outcome"] == "FAIL"
    assert black["measured"]["events"] == 1
    assert report.outcome == "FAIL"
    assert report.passed is False


def test_nonzero_timeout_and_oserror_are_error(monkeypatch, tmp_path: Path):
    for failure in (
        ProbeResult(rc=1, stdout="", stderr="decoder failed badly"),
        ProbeResult(rc=None, stdout="", stderr="", error="timeout"),
        ProbeResult(rc=None, stdout="", stderr="boom", error="oserror"),
    ):
        script = ScriptedProbes()
        script.ffprobe = failure
        script.decode = failure
        script.loud = failure
        script.silence = failure
        script.black = failure
        report = check(install(monkeypatch, script, tmp_path))
        assert report.outcome == "ERROR"
        assert report.passed is False
        for item in report.checks:
            assert item["outcome"] == "ERROR"
            assert item["measured"] is None
            assert item["detail"].startswith("probe_error: rc=")


def test_unparseable_ffprobe_is_error_and_does_not_score_picture(monkeypatch, tmp_path: Path):
    script = ScriptedProbes()
    script.ffprobe = ProbeResult(rc=0, stdout="{not json", stderr="")
    report = check(install(monkeypatch, script, tmp_path))
    container = by_id(report, "container")
    assert container["outcome"] == "ERROR"
    assert container["measured"] is None
    assert "unparseable" in container["detail"]
    assert by_id(report, "sample_rate")["outcome"] == "ERROR"
    assert by_id(report, "loudness")["outcome"] == "PASS"
    assert by_id(report, "loudness")["measured"]["integrated_lufs"] == -14.0
    assert report.outcome == "ERROR"


def test_error_outranks_fail(monkeypatch, tmp_path: Path):
    script = ScriptedProbes(ffprobe_stdout=probe_json(width=100, height=100))
    script.decode = ProbeResult(rc=183, stdout="", stderr="Invalid data found when processing input\n")
    script.loud = ProbeResult(rc=0, stdout="", stderr=QUIET_SUMMARY)
    report = check(install(monkeypatch, script, tmp_path))
    assert by_id(report, "dimensions")["outcome"] == "FAIL"
    assert by_id(report, "loudness")["outcome"] == "FAIL"
    assert by_id(report, "decode")["outcome"] == "ERROR"
    assert by_id(report, "decode")["measured"] is None
    assert "Invalid data found when processing input" in by_id(report, "decode")["detail"]
    assert report.outcome == "ERROR"
    assert report.passed is False


def test_decode_stderr_with_zero_exit_is_error(monkeypatch, tmp_path: Path):
    script = ScriptedProbes()
    script.decode = ProbeResult(rc=0, stdout="", stderr="concealed decoding error\n")
    report = check(install(monkeypatch, script, tmp_path))
    decode = by_id(report, "decode")
    assert decode["outcome"] == "ERROR"
    assert "concealed decoding error" in decode["detail"]
    assert by_id(report, "loudness")["outcome"] == "PASS"
    assert report.outcome == "ERROR"
    assert report.passed is False


def test_missing_binaries_are_error(monkeypatch, tmp_path: Path):
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"not a media file")
    monkeypatch.setattr("video_qc.run.find_binary", lambda names: None)
    report = check(path)
    assert report.outcome == "ERROR"
    assert report.passed is False
    assert report.checks
    for item in report.checks:
        assert item["outcome"] == "ERROR"
        assert item["detail"] == FFMPEG_REQUIRED


def test_missing_ffprobe_still_runs_ffmpeg_and_stays_error(monkeypatch, tmp_path: Path):
    script = ScriptedProbes()

    def find(names: tuple[str, ...]) -> str | None:
        return None if names == ("ffprobe",) else names[0]

    path = tmp_path / "clip.mp4"
    path.write_bytes(b"bytes")
    monkeypatch.setattr("video_qc.run.find_binary", find)
    monkeypatch.setattr("video_qc.run.run_probe", script)
    report = check(path)
    assert by_id(report, "container")["outcome"] == "ERROR"
    assert by_id(report, "loudness")["outcome"] == "PASS"
    assert report.outcome == "ERROR"
    assert not any(Path(argv[0]).name.startswith("ffprobe") for argv, _timeout in script.calls)


def test_extra_check_exception_does_not_abort_later_checks(monkeypatch, tmp_path: Path):
    script = ScriptedProbes()
    path = install(monkeypatch, script, tmp_path)

    def boom(media: Path, config: QCConfig) -> dict:
        raise RuntimeError("nope")

    def later(media: Path, config: QCConfig) -> dict:
        return {
            "id": "later",
            "label": "Later",
            "passed": False,
            "outcome": "FAIL",
            "measured": 1,
            "rule": "later rule",
            "detail": "later failed",
        }

    def not_a_dict(media: Path, config: QCConfig) -> str:
        return "nope"

    report = check(path, extra_checks=[boom, later, not_a_dict])
    assert by_id(report, "boom")["outcome"] == "ERROR"
    assert "RuntimeError: nope" in by_id(report, "boom")["detail"]
    assert by_id(report, "later")["outcome"] == "FAIL"
    assert by_id(report, "later")["measured"] == 1
    assert by_id(report, "not_a_dict")["outcome"] == "ERROR"
    assert "str" in by_id(report, "not_a_dict")["detail"]
    ids = [item["id"] for item in report.checks]
    assert ids.index("boom") < ids.index("later") < ids.index("not_a_dict")
    assert by_id(report, "container")["outcome"] == "PASS"
    assert report.outcome == "ERROR"


def test_passed_true_on_an_error_outcome_is_forced_false(monkeypatch, tmp_path: Path):
    script = ScriptedProbes()
    path = install(monkeypatch, script, tmp_path)

    def confused(media: Path, config: QCConfig) -> dict:
        return {"id": "confused", "label": "Confused", "passed": True, "outcome": "ERROR", "rule": "x"}

    report = check(path, extra_checks=[confused])
    item = by_id(report, "confused")
    assert item["outcome"] == "ERROR"
    assert item["passed"] is False
    assert report.passed is False


def test_no_audio_from_ffprobe_skips_audio_filters(monkeypatch, tmp_path: Path):
    script = ScriptedProbes(ffprobe_stdout=probe_json(audio=False))
    report = check(install(monkeypatch, script, tmp_path))
    assert by_id(report, "sample_rate") == {
        **by_id(report, "sample_rate"),
        "outcome": "FAIL",
        "passed": False,
        "measured": None,
        "detail": NO_AUDIO,
    }
    assert by_id(report, "loudness")["outcome"] == "ERROR"
    assert by_id(report, "loudness")["detail"] == NO_AUDIO
    assert by_id(report, "silence")["detail"] == NO_AUDIO
    assert by_id(report, "container")["outcome"] == "FAIL"
    blobs = [" ".join(argv) for argv, _timeout in script.calls]
    assert not any("ebur128" in blob for blob in blobs)
    assert not any("silencedetect" in blob for blob in blobs)
    assert any("-xerror" in blob for blob in blobs)
    assert report.outcome == "ERROR"
    assert report.passed is False


def test_no_audio_stderr_is_not_dumped(monkeypatch, tmp_path: Path):
    script = ScriptedProbes()
    script.ffprobe = ProbeResult(rc=1, stdout="", stderr="Invalid data found when processing input")
    noise = "\n".join(f"Lavf noise line {i} bitrate global headers" for i in range(40))
    noise += "\nStream specifier '' matches no streams.\nError opening output files: Invalid argument\n"
    script.loud = ProbeResult(rc=1, stdout="", stderr=noise)
    script.silence = ProbeResult(rc=1, stdout="", stderr=noise)
    report = check(install(monkeypatch, script, tmp_path))
    loud = by_id(report, "loudness")
    silence = by_id(report, "silence")
    assert loud["detail"] == NO_AUDIO
    assert silence["detail"] == NO_AUDIO
    assert "Lavf" not in loud["detail"]
    assert "bitrate" not in loud["detail"]
    assert "Invalid argument" not in loud["detail"]
    sample = by_id(report, "sample_rate")
    assert sample["outcome"] == "ERROR"
    assert sample["measured"] is None
    assert sample["detail"].startswith("probe_error:")


def test_long_probe_stderr_stays_short_on_the_check(monkeypatch, tmp_path: Path):
    script = ScriptedProbes()
    script.decode = ProbeResult(rc=1, stdout="", stderr="\n".join(f"LINE-{i:02d} " + ("y" * 90) for i in range(30)))
    report = check(install(monkeypatch, script, tmp_path))
    detail = by_id(report, "decode")["detail"]
    assert detail.startswith("probe_error: rc=1 ")
    assert "LINE-29" in detail
    assert "LINE-00" not in detail
    assert len(detail) < 360


def test_missing_file_is_error_without_a_probe(monkeypatch, tmp_path: Path):
    def explode(argv, *, timeout):
        raise AssertionError("probes must not run when the file is missing")

    monkeypatch.setattr("video_qc.run.run_probe", explode)
    report = check(tmp_path / "missing.mp4")
    assert report.outcome == "ERROR"
    assert report.passed is False
    ids = [item["id"] for item in report.checks]
    assert ids == [
        "decode",
        "container",
        "dimensions",
        "duration",
        "fps",
        "sample_rate",
        "loudness",
        "silence",
        "black_frames",
    ]
    for item in report.checks:
        assert item["outcome"] == "ERROR"
        assert str(tmp_path / "missing.mp4") in item["detail"]
        assert "file not found" in item["detail"]


def test_silence_can_be_disabled_and_captions_are_optional(monkeypatch, tmp_path: Path):
    script = ScriptedProbes(ffprobe_stdout=probe_json(duration="10.0"))
    path = install(monkeypatch, script, tmp_path)
    report = check(path, QCConfig.short(silence_enabled=False))
    assert "silence" not in {item["id"] for item in report.checks}
    assert not any("silencedetect" in " ".join(argv) for argv, _timeout in script.calls)
    assert report.outcome == "PASS"

    script.calls.clear()
    covered = check(path, QCConfig.short(captions=CAPTIONS))
    captions = by_id(covered, "captions")
    assert captions["outcome"] == "PASS"
    assert captions["measured"]["coverage"] == 0.95
    assert captions["measured"]["lines"] == 2

    low = tmp_path / "low.ass"
    low.write_text("Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,Hello\n", encoding="utf-8")
    sparse = check(path, QCConfig.short(captions=low))
    assert by_id(sparse, "captions")["outcome"] == "FAIL"
    assert by_id(sparse, "captions")["measured"]["coverage"] == 0.1

    missing_caps = check(path, QCConfig.short(captions=tmp_path / "nope.ass"))
    assert by_id(missing_caps, "captions")["outcome"] == "FAIL"


def test_duration_and_fps_boundaries(monkeypatch, tmp_path: Path):
    def run(**kwargs):
        script = ScriptedProbes(ffprobe_stdout=probe_json(**kwargs))
        return check(install(monkeypatch, script, tmp_path))

    assert by_id(run(duration="3.0"), "duration")["outcome"] == "PASS"
    assert by_id(run(duration="2.99"), "duration")["outcome"] == "FAIL"
    assert by_id(run(duration="60.0"), "duration")["outcome"] == "PASS"
    assert by_id(run(duration="60.01"), "duration")["outcome"] == "FAIL"
    assert by_id(run(r_frame_rate="24/1", avg_frame_rate="24/1"), "fps")["outcome"] == "PASS"
    assert by_id(run(r_frame_rate="23/1", avg_frame_rate="23/1"), "fps")["outcome"] == "FAIL"
    assert by_id(run(r_frame_rate="60/1", avg_frame_rate="60/1"), "fps")["outcome"] == "PASS"
    assert by_id(run(r_frame_rate="61/1", avg_frame_rate="61/1"), "fps")["outcome"] == "FAIL"
    assert by_id(run(r_frame_rate="30/1", avg_frame_rate="295/10"), "fps")["outcome"] == "PASS"
    assert by_id(run(r_frame_rate="30/1", avg_frame_rate="294/10"), "fps")["outcome"] == "FAIL"


def test_missing_or_unparsable_duration_and_fps_are_error(monkeypatch, tmp_path: Path):
    missing = ScriptedProbes(
        ffprobe_stdout=probe_json(omit_duration=True, r_frame_rate=None, avg_frame_rate=None),
    )
    path = install(monkeypatch, missing, tmp_path)
    report = check(path, QCConfig.short(captions=CAPTIONS))
    duration = by_id(report, "duration")
    fps = by_id(report, "fps")
    assert duration["outcome"] == "ERROR"
    assert duration["passed"] is False
    assert duration["measured"] is None
    assert duration["detail"] == "probe_error: duration missing or unparsable"
    assert "outside" not in duration["detail"]
    assert fps["outcome"] == "ERROR"
    assert fps["measured"] is None
    assert fps["detail"] == "probe_error: frame rate missing or unparsable"
    assert by_id(report, "captions")["outcome"] == "ERROR"
    assert by_id(report, "sample_rate")["outcome"] == "PASS"
    assert report.outcome == "ERROR"
    assert report.passed is False

    garbled = ScriptedProbes(
        ffprobe_stdout=probe_json(r_frame_rate="nope", avg_frame_rate="0/0"),
    )
    report = check(install(monkeypatch, garbled, tmp_path))
    assert by_id(report, "fps")["outcome"] == "ERROR"
    assert by_id(report, "fps")["measured"] is None
    assert by_id(report, "duration")["outcome"] == "PASS"

    zero = ScriptedProbes(
        ffprobe_stdout=probe_json(duration="0", r_frame_rate="0/1", avg_frame_rate="0/1"),
    )
    report = check(install(monkeypatch, zero, tmp_path))
    assert by_id(report, "duration")["outcome"] == "FAIL"
    assert by_id(report, "duration")["measured"] == 0.0
    assert "outside" in by_id(report, "duration")["detail"]
    fps = by_id(report, "fps")
    assert fps["outcome"] == "FAIL"
    assert fps["measured"] == {"r_fps": 0.0, "avg_fps": 0.0}


def test_landscape_profile_and_mdat_first_container(monkeypatch, tmp_path: Path):
    script = ScriptedProbes(
        ffprobe_stdout=probe_json(width=1920, height=1080, duration="120.0"),
    )
    path = install(monkeypatch, script, tmp_path, faststart=False)
    report = check(path, QCConfig.landscape())
    assert by_id(report, "dimensions")["outcome"] == "PASS"
    assert by_id(report, "duration")["outcome"] == "PASS"
    container = by_id(report, "container")
    assert container["outcome"] == "FAIL"
    assert container["measured"]["faststart"] is False
    assert report.outcome == "FAIL"


def test_profile_defaults():
    short = QCConfig.short()
    assert (short.width, short.height) == (1080, 1920)
    assert (short.min_duration_s, short.max_duration_s) == (3.0, 60.0)
    assert short.sample_rate == 48000
    assert short.silence_enabled is True
    landscape = QCConfig.landscape()
    assert (landscape.width, landscape.height) == (1920, 1080)
    assert landscape.max_duration_s == 3600.0
    assert landscape.profile_name == "landscape"
    custom = QCConfig.short(captions="caps.ass", sample_rate=44100)
    assert custom.captions == Path("caps.ass")
    assert custom.sample_rate == 44100


def test_summary_values_are_the_ones_from_the_good_fixture():
    # Guards the fixture itself: progress says -20, summary says -14.
    assert "I: -20.0 LUFS" in GOOD_SUMMARY
    assert "I:         -14.0 LUFS" in GOOD_SUMMARY
