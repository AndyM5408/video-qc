"""Real FFmpeg clips. These run in CI; locally they skip only if the binaries are absent."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from support import video_qc_exe
from video_qc import check, is_mp4_faststart

pytestmark = pytest.mark.integration


def _ffmpeg(*args: str) -> None:
    proc = subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"ffmpeg failed ({proc.returncode}): {proc.stderr[-1500:]}")


def _video(color: str, duration: str = "4") -> list[str]:
    return ["-f", "lavfi", "-i", f"color=c={color}:s=1080x1920:r=30:d={duration}"]


def _encode_norm(path: Path, *, color: str = "blue", faststart: bool = True, rate: int = 48000) -> None:
    # The lavfi sine source on FFmpeg 6 has no amplitude option and is not 0 dBFS.
    # loudnorm is what lands integrated loudness near -14 LUFS with true peak under -1 dBTP.
    args = [
        *_video(color),
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=1000:sample_rate={rate}:duration=4",
        "-filter_complex",
        "[1:a]loudnorm=I=-14:TP=-1.5:LRA=7[a]",
        "-map",
        "0:v",
        "-map",
        "[a]",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        "ultrafast",
        "-crf",
        "30",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-ar",
        str(rate),
    ]
    if faststart:
        args.append("-movflags")
        args.append("+faststart")
    args.extend(["-shortest", str(path)])
    _ffmpeg(*args)


@pytest.fixture(scope="module")
def clips(tmp_path_factory: pytest.TempPathFactory, ffmpeg_required: tuple[str, str]) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("clips")
    good = root / "good.mp4"
    silent = root / "silent.mp4"
    black = root / "black.mp4"
    rate_24k = root / "rate24k.mp4"
    nofast = root / "nofast.mp4"
    no_audio = root / "noaudio.mp4"
    _encode_norm(good)
    _ffmpeg(
        *_video("blue"),
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=48000:cl=stereo:d=4",
        "-map",
        "0:v",
        "-map",
        "1:a",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        "ultrafast",
        "-crf",
        "30",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-ar",
        "48000",
        "-movflags",
        "+faststart",
        "-shortest",
        str(silent),
    )
    _encode_norm(black, color="black")
    _encode_norm(rate_24k, rate=24000)
    _encode_norm(nofast, faststart=False)
    _ffmpeg(
        *_video("blue"),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        "ultrafast",
        "-crf",
        "30",
        "-movflags",
        "+faststart",
        str(no_audio),
    )
    data = good.read_bytes()
    trunc = root / "trunc.mp4"
    trunc.write_bytes(data[: max(1, len(data) // 100)])
    return {
        "good": good,
        "silent": silent,
        "black": black,
        "rate_24k": rate_24k,
        "nofast": nofast,
        "no_audio": no_audio,
        "trunc": trunc,
    }


def _item(report, check_id: str) -> dict:
    return next(item for item in report.checks if item["id"] == check_id)


def test_binaries_are_real(ffmpeg_required: tuple[str, str]):
    ffmpeg, ffprobe = ffmpeg_required
    for binary in (ffmpeg, ffprobe):
        proc = subprocess.run([binary, "-version"], capture_output=True, text=True, check=False)
        assert proc.returncode == 0
        assert "ffmpeg version" in proc.stdout.lower() or "ffprobe version" in proc.stdout.lower()


def test_good_clip_passes(clips: dict[str, Path]):
    assert is_mp4_faststart(clips["good"]) is True
    report = check(clips["good"])
    assert report.outcome == "PASS", json.dumps(report.to_dict(), indent=2)
    assert report.passed is True
    for item in report.checks:
        assert item["outcome"] == "PASS", json.dumps(item, indent=2)
    loud = _item(report, "loudness")["measured"]
    assert -16.0 <= loud["integrated_lufs"] <= -12.0
    assert loud["true_peak_dbtp"] <= -1.0
    assert _item(report, "sample_rate")["measured"] == 48000
    assert _item(report, "decode")["outcome"] == "PASS"


def test_silent_clip_fails_silence_not_error(clips: dict[str, Path]):
    report = check(clips["silent"])
    silence = _item(report, "silence")
    loud = _item(report, "loudness")
    assert silence["outcome"] == "FAIL", json.dumps(report.to_dict(), indent=2)
    assert silence["measured"]["max_gap_s"] > 1.5
    assert loud["outcome"] == "FAIL"
    assert "out of range" in loud["detail"]
    assert _item(report, "decode")["outcome"] == "PASS"
    assert report.outcome == "FAIL"
    assert report.passed is False


def test_black_clip_fails_black_frames(clips: dict[str, Path]):
    report = check(clips["black"])
    black = _item(report, "black_frames")
    assert black["outcome"] == "FAIL", json.dumps(report.to_dict(), indent=2)
    assert black["measured"]["events"] >= 1
    assert _item(report, "loudness")["outcome"] == "PASS"
    assert report.outcome == "FAIL"
    assert report.passed is False


def test_24khz_clip_fails_sample_rate(clips: dict[str, Path]):
    report = check(clips["rate_24k"])
    sample = _item(report, "sample_rate")
    assert sample["outcome"] == "FAIL", json.dumps(report.to_dict(), indent=2)
    assert sample["measured"] == 24000
    assert report.outcome == "FAIL"
    assert report.passed is False


def test_non_faststart_fails_container(clips: dict[str, Path]):
    assert is_mp4_faststart(clips["nofast"]) is False
    report = check(clips["nofast"])
    container = _item(report, "container")
    assert container["outcome"] == "FAIL", json.dumps(report.to_dict(), indent=2)
    assert container["measured"]["faststart"] is False
    assert _item(report, "decode")["outcome"] == "PASS"
    assert _item(report, "loudness")["outcome"] == "PASS"
    assert report.outcome == "FAIL"


def test_video_only_reports_no_audio_stream(clips: dict[str, Path]):
    report = check(clips["no_audio"])
    sample = _item(report, "sample_rate")
    loud = _item(report, "loudness")
    silence = _item(report, "silence")
    assert sample["outcome"] == "FAIL"
    assert sample["detail"] == "no audio stream"
    assert loud["outcome"] == "ERROR"
    assert loud["detail"] == "no audio stream"
    assert silence["detail"] == "no audio stream"
    for detail in (sample["detail"], loud["detail"], silence["detail"]):
        assert "Lavf" not in detail
        assert "bitrate" not in detail
        assert "global headers" not in (detail or "")
    assert report.outcome == "ERROR"
    assert report.passed is False


def test_truncated_mp4_is_not_a_pass(clips: dict[str, Path]):
    original = clips["good"].stat().st_size
    truncated = clips["trunc"].stat().st_size
    assert truncated <= max(1, original // 100)
    report = check(clips["trunc"])
    decode = _item(report, "decode")
    assert decode["outcome"] == "ERROR", json.dumps(report.to_dict(), indent=2)
    assert decode["passed"] is False
    assert decode["measured"] is None
    assert report.outcome != "PASS"
    assert report.passed is False
    assert report.outcome == "ERROR"


def test_cli_on_real_clips(clips: dict[str, Path]):
    exe = video_qc_exe()
    good = subprocess.run([exe, "check", str(clips["good"]), "--json"], capture_output=True, text=True, check=False)
    assert good.returncode == 0, good.stdout + good.stderr
    payload = json.loads(good.stdout)
    assert payload["passed"] is True
    assert payload["outcome"] == "PASS"
    assert {item["id"] for item in payload["checks"]} >= {
        "decode",
        "container",
        "dimensions",
        "duration",
        "fps",
        "sample_rate",
        "loudness",
        "silence",
        "black_frames",
    }

    failed = subprocess.run([exe, "check", str(clips["nofast"])], capture_output=True, text=True, check=False)
    assert failed.returncode == 1, failed.stdout + failed.stderr
    assert "overall: FAIL" in failed.stdout
    assert "container" in failed.stdout

    broken = subprocess.run(
        [exe, "check", str(clips["trunc"]), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert broken.returncode == 2, broken.stdout + broken.stderr
    body = json.loads(broken.stdout)
    assert body["passed"] is False
    assert body["outcome"] == "ERROR"

