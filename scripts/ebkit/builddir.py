"""Prepare the build directory so that other users cannot interfere with it.

A fast build directory usually lives on a node-local disk that every user can
write to (``/dev/shm``, ``/tmp``). There another user can create the expected
path first and then replace files of the build. The checks here refuse to build
in such a place.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from ebkit.config import ConfigError

PRIVATE_MODE = 0o700
OTHERS_WRITE = stat.S_IWGRP | stat.S_IWOTH


def prepare_build_dir(path: Path) -> None:
    """Create ``path`` if needed and make sure only the current user controls it.

    The directory itself must be a real directory of the current user that
    nobody else can write to. When an ancestor is writable by everyone, every
    directory between it and ``path`` must also belong to the current user.
    Raises ``ConfigError`` otherwise.
    """
    try:
        os.makedirs(path, mode=PRIVATE_MODE, exist_ok=True)
    except OSError as exc:
        raise ConfigError(f"buildpath: cannot create {path}: {exc}") from exc
    uid = os.getuid()
    _require_owned(path, uid)
    if stat.S_IMODE(os.lstat(path).st_mode) & OTHERS_WRITE:
        raise ConfigError(
            f"buildpath: {path} is writable by other users; run: chmod 700 {path}"
        )
    below = [path]
    for parent in path.parents:
        if os.stat(parent).st_mode & stat.S_IWOTH:
            for entry in below:
                _require_owned(entry, uid)
            return
        below.append(parent)


def _require_owned(path: Path, uid: int) -> None:
    """Refuse a symbolic link or a directory of another user."""
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode):
        raise ConfigError(f"buildpath: {path} is a symbolic link")
    if info.st_uid != uid:
        raise ConfigError(f"buildpath: {path} belongs to another user")
