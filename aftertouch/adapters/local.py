"""Local transport checks shared by inference and explicit model lookup."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from .base import ModelError, ModelIssue


def check_socket(p: Path) -> None:
    try:
        meta = p.lstat()
        parent = p.parent.stat()
    except OSError as exc:
        raise ModelError(
            "Start the local model server first", issue=ModelIssue.UNREACHABLE
        ) from exc
    if (
        not stat.S_ISSOCK(meta.st_mode)
        or meta.st_uid != os.getuid()
        or parent.st_uid != os.getuid()
        or parent.st_mode & 0o077
    ):
        raise ModelError("Use a private directory for the local socket", issue=ModelIssue.SETUP)
