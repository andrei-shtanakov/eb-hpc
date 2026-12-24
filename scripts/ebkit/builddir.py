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


def prepare_build_dir(path: Path) -> Path:
    """Create ``path`` if needed and make sure only the current user controls it.

    The directory itself must be a real directory of the current user that
    nobody else can write to. Every ancestor that everyone can write to must be
    a sticky directory of root or the current user, and every directory between
    such an ancestor and ``path`` must belong to the current user or root and
    must not let others rename its entries. Raises ``ConfigError`` otherwise.

    Returns the physical path of the directory. Building there, rather than
    under the path as written, keeps later changes of symbolic links on the
    way from redirecting the build.
    """
    uid = os.getuid()
    _create_private(path)
    _require_owned(path, {uid})
    if stat.S_IMODE(os.lstat(path).st_mode) & OTHERS_WRITE:
        raise ConfigError(
            f"buildpath: {path} is writable by other users; run: chmod 700 {path}"
        )
    # The path as written and the physical path behind its symbolic links.
    physical = Path(os.path.realpath(path))
    for candidate in dict.fromkeys((path, physical)):
        _check_ancestors(candidate, uid)
    return physical


def _check_ancestors(path: Path, uid: int) -> None:
    """Apply the shared-directory rules to every ancestor of ``path``."""
    below: list[Path] = []
    for parent in path.parents:
        info = os.stat(parent)
        if info.st_mode & stat.S_IWOTH:
            if not info.st_mode & stat.S_ISVTX or info.st_uid not in (0, uid):
                raise ConfigError(f"buildpath: {parent} is an unsafe shared directory")
            for entry in below:
                _require_owned(entry, {0, uid})
                _require_closed(entry)
        below.append(parent)


def _create_private(path: Path) -> None:
    """Create ``path`` and its missing ancestors, each with mode 700."""
    missing = [p for p in (path, *path.parents) if not os.path.lexists(p)]
    try:
        for directory in reversed(missing):
            try:
                os.mkdir(directory, PRIVATE_MODE)
            except FileExistsError:
                continue  # created meanwhile; the checks below judge it
        if not os.path.isdir(path):
            raise NotADirectoryError(f"not a directory: {path}")
    except OSError as exc:
        raise ConfigError(f"buildpath: cannot create {path}: {exc}") from exc


def _require_owned(path: Path, owners: set[int]) -> None:
    """Refuse a symbolic link or a directory of an untrusted user."""
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode):
        raise ConfigError(f"buildpath: {path} is a symbolic link")
    if info.st_uid not in owners:
        raise ConfigError(f"buildpath: {path} belongs to another user")


def _require_closed(path: Path) -> None:
    """Refuse a directory in which other users can rename entries."""
    mode = os.lstat(path).st_mode
    if mode & OTHERS_WRITE and not mode & stat.S_ISVTX:
        raise ConfigError(f"buildpath: {path} is writable by other users")
