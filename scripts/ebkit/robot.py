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
import tempfile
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
SEARCH_PATHS = ("PATH", "PYTHONPATH")
AMBIGUOUS = "several files of this name in one robot path"
NO_EB = (
    "the eb command was not found; load the EasyBuild module first "
    "(for example: module load EasyBuild)"
)
KIT_PATHS_ONLY = "so only the robot paths of the kit configuration were searched"


@dataclass(frozen=True)
class SearchPath:
    """Directories searched for easyconfigs, the one that wins first.

    ``reason`` says why EasyBuild could not be asked; the directories are
    then only those of the kit configuration. It is empty when it was asked.
    """

    paths: tuple[Path, ...]
    reason: str = ""

    @property
    def complete(self) -> bool:
        """Whether the directories are those EasyBuild itself searches."""
        return not self.reason

    @property
    def note(self) -> str:
        """Return the sentence that tells the user the search was partial."""
        return f"{self.reason}, {KIT_PATHS_ONLY}"


@dataclass(frozen=True)
class Found:
    """What a file name resolves to.

    ``winner`` is the file EasyBuild takes, ``shadowed`` the copies in
    directories of lower priority. When one robot path holds several files
    of the name, which of them EasyBuild takes depends on its index, so
    there is no winner and the files are listed as ``ambiguous``.
    """

    winner: Path | None = None
    shadowed: tuple[Path, ...] = ()
    ambiguous: tuple[Path, ...] = ()


def child_env(env: Mapping[str, str]) -> dict[str, str]:
    """Return ``env`` without empty or relative entries in the search paths."""
    cleaned = dict(env)
    for name in SEARCH_PATHS:
        if name in cleaned:
            entries = cleaned[name].split(os.pathsep)
            cleaned[name] = os.pathsep.join(e for e in entries if os.path.isabs(e))
    return cleaned


def search_path(config: KitConfig, environ: Mapping[str, str]) -> SearchPath:
    """Return the robot search path of EasyBuild under the kit environment.

    ``eb`` runs in a fresh directory and without relative entries in the
    search paths, so the caller's directory does not decide what is run.
    """
    env = child_env({**environ, **build_env(config)})
    kit_paths = tuple(config.extra_robot_paths)
    command = "eb --show-config"
    try:
        with tempfile.TemporaryDirectory(prefix="eb-kit-") as directory:
            done = subprocess.run(
                ["eb", "--show-config"],
                env=env,
                cwd=directory,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                encoding="utf-8",
                errors="replace",
                timeout=SHOW_CONFIG_TIMEOUT,
                check=False,
            )
    except FileNotFoundError:
        return SearchPath(kit_paths, NO_EB)
    except OSError as error:
        return SearchPath(kit_paths, f"eb could not be started: {error.strerror}")
    except subprocess.TimeoutExpired:
        limit = f"{SHOW_CONFIG_TIMEOUT} seconds"
        return SearchPath(kit_paths, f"{command} did not finish in {limit}")
    if done.returncode != 0:
        code = done.returncode
        return SearchPath(kit_paths, f"{command} ended with exit code {code}")
    line = ROBOT_PATHS_LINE.search(done.stdout)
    if line is None:
        return SearchPath(kit_paths, f"{command} printed no robot-paths line")
    paths = (Path(part) for part in line.group("paths").split(", ") if part.strip())
    return SearchPath(tuple(paths))


def locate(name: str, paths: Iterable[Path]) -> list[Path]:
    """Return every file called ``name``, in the order of the directories."""
    return [match for path in paths for match in _below(name, path)]


def resolve(name: str, paths: Iterable[Path]) -> Found:
    """Say which file EasyBuild takes for ``name`` called from this directory."""
    groups = [group for group in (_below(name, path) for path in paths) if group]
    here = Path(name)
    if here.is_file():
        local = here.resolve()
        rest = (match for group in groups for match in group if match != local)
        return Found(local, tuple(rest))
    if not groups:
        return Found()
    first, *later = groups
    shadowed = tuple(match for group in later for match in group)
    if len(first) > 1:
        return Found(None, shadowed, tuple(first))
    return Found(first[0], shadowed)


def _below(name: str, top: Path) -> list[Path]:
    """Return the files called ``name`` below ``top``, following links.

    EasyBuild follows symbolic links when it indexes a robot path, so the
    search does too; a directory already visited is not entered again.
    """
    matches = []
    seen: set[tuple[int, int]] = set()
    _first_visit(top, seen)
    for directory, subdirs, files in os.walk(top, followlinks=True):
        kept = sorted(d for d in subdirs if d not in IGNORED_DIRS)
        subdirs[:] = [d for d in kept if _first_visit(Path(directory) / d, seen)]
        if name in files:
            matches.append(Path(directory) / name)
    return matches


def _first_visit(directory: Path, seen: set[tuple[int, int]]) -> bool:
    try:
        status = directory.stat()
    except OSError:
        return False
    key = (status.st_dev, status.st_ino)
    if key in seen:
        return False
    seen.add(key)
    return True
