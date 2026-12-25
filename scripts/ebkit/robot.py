"""Find an easyconfig file by name the way EasyBuild does.

EasyBuild takes a bare file name from the current directory if it is there,
and otherwise from the first directory of its robot search path that holds a
file of that name anywhere below it. A file of the same name in a later
directory is shadowed. The order of the search path is known to EasyBuild
alone, because its own easyconfigs are appended to the configured ones, so
the path is asked from ``eb --show-config``, which reads no easyconfig.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from ebkit.config import KitConfig, build_env

# A name that EasyBuild looks up in its robot paths: no directory, no option.
EASYCONFIG_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*\.eb")
# Directories that EasyBuild does not search.
IGNORED_DIRS = frozenset({".git", ".svn", "__archive__"})
ROBOT_PATHS_LINE = re.compile(r"^robot-paths\s+\(\w\)\s+=\s+(?P<paths>.+)$", re.M)
SHOW_CONFIG_TIMEOUT = 60
INCOMPLETE = (
    "EasyBuild did not tell its robot search path, so only the robot paths "
    "of the kit configuration were searched"
)


@dataclass(frozen=True)
class SearchPath:
    """Directories searched for easyconfigs, the one that wins first.

    ``complete`` is false when EasyBuild could not be asked: the directories
    are then only those of the kit configuration.
    """

    paths: tuple[Path, ...]
    complete: bool


def search_path(config: KitConfig, environ: Mapping[str, str]) -> SearchPath:
    """Return the robot search path of EasyBuild under the kit environment."""
    env = {**environ, **build_env(config)}
    try:
        done = subprocess.run(
            ["eb", "--show-config"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            errors="replace",
            timeout=SHOW_CONFIG_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return SearchPath(tuple(config.extra_robot_paths), False)
    line = ROBOT_PATHS_LINE.search(done.stdout) if done.returncode == 0 else None
    if line is None:
        return SearchPath(tuple(config.extra_robot_paths), False)
    paths = (Path(part) for part in line.group("paths").split(", ") if part.strip())
    return SearchPath(tuple(paths), True)


def locate(name: str, paths: Iterable[Path]) -> list[Path]:
    """Return the files called ``name``, one per directory, the winner first."""
    found = (_first_below(name, path) for path in paths)
    return [path for path in found if path is not None]


def resolve(name: str, paths: Iterable[Path]) -> list[Path]:
    """Like ``locate``, but a file in the current directory comes first."""
    here = Path(name)
    local = [here.resolve()] if here.is_file() else []
    return [*local, *(path for path in locate(name, paths) if path not in local)]


def _first_below(name: str, top: Path) -> Path | None:
    for directory, subdirs, files in os.walk(top):
        subdirs[:] = sorted(d for d in subdirs if d not in IGNORED_DIRS)
        if name in files:
            return Path(directory) / name
    return None
