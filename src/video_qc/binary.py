"""Locate ffmpeg and ffprobe without extra dependencies."""

from __future__ import annotations

import os
import shutil
from pathlib import Path


def find_binary(names: tuple[str, ...]) -> str | None:
    """Return the first executable found for ``names``.

    ``shutil.which`` is tried first. On macOS a Homebrew or system prefix is
    often absent from a non-login ``PATH``, so those directories are checked
    next.
    """
    for name in names:
        found = shutil.which(name)
        if found:
            return found
        for prefix in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
            candidate = Path(prefix, name)
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    return None
