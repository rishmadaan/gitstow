# SPDX-FileCopyrightText: 2026 rishmadaan
# SPDX-License-Identifier: GPL-3.0-or-later

"""Replace a file's contents without ever leaving it empty or cut short."""

from __future__ import annotations

import contextlib
import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import TextIO


@contextlib.contextmanager
def replacing(path: Path, encoding: str | None = "utf-8") -> Iterator[TextIO]:
    """Write beside the file, then swap: a save that fails (a full disk) keeps the old contents.

    Each save gets its own side file, so two at once never write into each other's.
    """
    target = path.resolve()  # a symlinked file stays a symlink
    if target.exists():
        # The swap would get past a read-only file, or a link the system cannot follow: opening the
        # name as given refuses both. Not `target`: resolve() can make a broken link look sound.
        open(path, "r+").close()
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix="gitstow-", suffix=".tmp")
    try:
        with open(fd, "w", encoding=encoding) as f:
            yield f
        if target.exists():
            shutil.copymode(target, tmp)
        os.replace(tmp, target)
    except BaseException:
        os.unlink(tmp)
        raise
