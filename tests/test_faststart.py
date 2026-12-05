"""moov-before-mdat and mdat-before-moov byte fixtures."""

from __future__ import annotations

import struct
from pathlib import Path

from support import box, faststart_bytes, mdat_first_bytes
from video_qc import is_mp4_faststart


def test_moov_before_mdat_is_faststart(tmp_path: Path):
    path = tmp_path / "fast.mp4"
    path.write_bytes(faststart_bytes())
    assert is_mp4_faststart(path) is True


def test_mdat_before_moov_is_not_faststart(tmp_path: Path):
    path = tmp_path / "slow.mp4"
    path.write_bytes(mdat_first_bytes())
    assert is_mp4_faststart(path) is False


def test_64bit_moov_box_before_mdat(tmp_path: Path):
    payload = b"\x00" * 4
    moov = struct.pack(">I4sQ", 1, b"moov", 16 + len(payload)) + payload
    path = tmp_path / "wide.mp4"
    path.write_bytes(box(b"ftyp", b"isom") + moov + box(b"mdat", b"\x00" * 8))
    assert is_mp4_faststart(path) is True


def test_64bit_mdat_box_before_moov(tmp_path: Path):
    payload = b"\x00" * 8
    mdat = struct.pack(">I4sQ", 1, b"mdat", 16 + len(payload)) + payload
    path = tmp_path / "wide-slow.mp4"
    path.write_bytes(box(b"ftyp", b"isom") + mdat + box(b"moov", b"\x00" * 4))
    assert is_mp4_faststart(path) is False


def test_moov_without_mdat_counts_as_faststart(tmp_path: Path):
    path = tmp_path / "moov-only.mp4"
    path.write_bytes(box(b"ftyp", b"isom") + box(b"moov", b"\x00" * 4))
    assert is_mp4_faststart(path) is True


def test_truncated_or_missing_box_is_false(tmp_path: Path):
    short = tmp_path / "short.mp4"
    short.write_bytes(struct.pack(">I4s", 2, b"ftyp") + b"rest")
    assert is_mp4_faststart(short) is False
    assert is_mp4_faststart(tmp_path / "missing.mp4") is False
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    assert is_mp4_faststart(empty) is False
