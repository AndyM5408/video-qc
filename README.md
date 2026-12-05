# video-qc

Fail-closed video QC for FFmpeg: container, decode, loudness, silence, black frames, duration, and sample-rate checks that return PASS, FAIL, or ERROR — never a false pass when a probe fails.

## Why fail-closed

A probe that times out, exits non-zero, or omits a required `Summary:` is **ERROR**, not a green check. A measurement that was actually taken and then fell outside its threshold is **FAIL**. `passed` is true only when every check is PASS. ERROR outranks FAIL at the report level, and a measurement FAIL stays FAIL when some other check is ERROR.

Corruption is the same idea. A file that does not decode is not "a bit outside the loudness window." It is ERROR, so it cannot PASS.

## Install

Python 3.12 or newer, plus `ffmpeg` and `ffprobe` on `PATH`. This package does not vendor FFmpeg.

```bash
pip install .
# or, for development:
pip install -e ".[dev]"
```

```bash
brew install ffmpeg
sudo apt install ffmpeg
```

## CLI quick start

```bash
video-qc check clip.mp4
video-qc check clip.mp4 --profile landscape
video-qc check clip.mp4 --captions captions.ass --json
video-qc check clip.mp4 --width 1080 --height 1920 --min-duration 3 --max-duration 60 --sample-rate 48000
```

Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | PASS |
| 1 | FAIL |
| 2 | ERROR, including a missing file or a missing `ffmpeg` / `ffprobe` |

Human output is a short table of check id, outcome, and detail. `--json` prints the report object and nothing else.

`python -m video_qc check clip.mp4` is the same entry point.

## Library quick start

```python
from video_qc import check, QCConfig

report = check("clip.mp4")                          # QCConfig.short()
report = check("clip.mp4", QCConfig.landscape())
report = check("clip.mp4", QCConfig.short(captions="captions.ass"))

report.outcome   # "PASS" | "FAIL" | "ERROR"
report.passed    # True only for PASS
report.checks    # list of {id, label, passed, outcome, measured, rule, detail}
```

`check(..., extra_checks=[...])` runs extra callables after the built-in checks. Each one receives `(path, config)` and returns a check dict. An exception becomes an ERROR row, and later checks still run.

## Default checks and thresholds

These are the short-form defaults used in Andy's studio. Every threshold is a `QCConfig` field.

| Id | What it checks | Default | On failure |
| --- | --- | --- | --- |
| `decode` | `ffmpeg -v error -xerror -i FILE -f null -` exits 0 and writes no error text | 60s timeout | ERROR |
| `container` | MP4 container, H.264 video, AAC audio, `moov` before `mdat` | required | FAIL |
| `dimensions` | Picture size | 1080×1920 | FAIL |
| `duration` | Container duration | 3–60 s | FAIL if parsed and outside the range; ERROR if missing |
| `fps` | `r_frame_rate` inside 24–60 and within 0.5 of `avg_frame_rate` | constant | FAIL if parsed and outside the range; ERROR if missing |
| `sample_rate` | Audio sample rate | 48000 Hz | FAIL |
| `loudness` | EBU R128 integrated loudness and true peak | −16 to −12 LUFS, true peak ≤ −1 dBTP | FAIL |
| `silence` | `silencedetect` gaps | no gap longer than 1.5 s at −50 dB | FAIL |
| `black_frames` | `blackdetect` intervals | none at or above 0.5 s | FAIL |
| `captions` | ASS coverage, only when a captions path is set | ≥ 90% of duration | FAIL |

Picture, duration, fps, codecs, loudness, silence, black-frame, sample-rate, and caption thresholds are all configurable. Silence can be turned off with `silence_enabled=False`.

A duration or frame rate that was parsed and then fell outside its range is FAIL, including a real `0`. If `ffprobe` exits 0 but duration or either frame-rate field is missing or cannot be parsed, that check is ERROR. It is not scored as `0.0`. Caption coverage is ERROR in that same case, because coverage needs a duration.

### Decode is ERROR, not FAIL

`decode` runs `ffmpeg -hide_banner -nostdin -v error -xerror -i FILE -f null -` (the required decode command, plus `-hide_banner` and `-nostdin` so a banner or a waiting stdin cannot change the result). A non-zero exit, a timeout, or any error text is ERROR.

That is deliberate. FAIL means a probe succeeded and the measurement missed a range. A truncated or undecodable file did not produce a trustworthy measurement, so it must not PASS and it must not be described as "out of range."

### Loudness summary

Integrated loudness and true peak are read only from the text after `Summary:`. A progress line that contains `I:` or `Peak:` is not a result. Two cases are ERROR, with `measured` left empty:

- the process fails, times out, or the log has no `Summary:` token
- `Summary:` is present but integrated loudness or true peak cannot be parsed

A parsed `-inf` (what FFmpeg prints for digital silence) is a real measurement. It is scored against the range, so a silent file is FAIL when the number is outside −16..−12 LUFS, not ERROR "out of range" from a failed parse.

`ebur128` summary wording can differ across FFmpeg builds. The parser accepts `Peak:` / `True peak:` with `dBFS` or `dBTP`. CI runs the Ubuntu and Homebrew builds.

### No audio stream

If `ffprobe` reports no audio stream, sample rate is FAIL and loudness and silence are ERROR. The detail on each of those checks is `no audio stream`. The same detail is used when an audio filter's own message says the input has no audio stream. The raw FFmpeg log is not copied into the report.

If `ffprobe` itself fails before a sample rate is available, sample rate is ERROR. That is a failed probe, not a rate mismatch.

### Probe error text

Failed probes are reported as `probe_error: rc=<code> <tail>`. The tail is the last four non-empty stderr lines, trimmed to 300 characters, so a multi-megabyte progress log cannot fill the report.

## QCConfig / profiles

`QCConfig.short()` is 1080×1920 and 3–60 seconds. `QCConfig.landscape()` is 1920×1080 and 3–3600 seconds. CLI flags override the selected profile one field at a time:

```bash
video-qc check clip.mp4 --profile landscape --max-duration 90 --sample-rate 48000
```

Probe timeouts default to 30 seconds for `ffprobe` and 60 seconds for every `ffmpeg` pass, including decode. Set `ffprobe_timeout_s` and `ffmpeg_timeout_s` on `QCConfig`.

## Requirements

- Python 3.12+
- FFmpeg and `ffprobe` installed by you. No numpy, OpenCV, or other runtime dependencies.
- The `ebur128` summary text depends on the FFmpeg build. CI installs FFmpeg with `apt` on `ubuntu-latest` and Homebrew on `macos-latest`, then runs the full test suite, including the real-FFmpeg integration tests.

## Built with Grok Build

This repository is a small, standalone extract of a fail-closed QC policy that was developed with [Grok Build](https://grok.com/builders).

- The policy was written down first as an explicit task contract: objective, in-scope behavior, acceptance criteria, tests, and out-of-scope work.
- Grok Build implemented that contract on a dedicated branch in a private studio project.
- An independent review checked the change against the contract and against tests that actually ran. That review is why a missing loudness `Summary:` is ERROR, and why a `Summary:` that cannot be parsed is ERROR rather than a fake "out of range" FAIL.
- This repository is a decoupled rewrite of the reviewed design. The probe policy is the same. The sample-rate check, the decode-integrity check, and the CLI are part of this package. Product-specific studio code is not included.

## Contributing / tests

```bash
pip install -e ".[dev]"
pytest -q
```

Integration tests generate short synthetic clips with FFmpeg. They skip only when `ffmpeg` or `ffprobe` is missing. CI sets `VIDEO_QC_REQUIRE_FFMPEG=1`, so a missing binary fails the job instead of skipping.

## License

MIT. Copyright (c) 2026 Andrew Montgomery. See [LICENSE](LICENSE).
