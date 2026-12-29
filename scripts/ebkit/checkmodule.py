"""Load an installed module and check what it points at.

The module is loaded with Lmod under the module path of the kit. Lmod
answers with Python code that changes the environment; that code is read as
data and never executed. With the resulting environment the install prefix,
the paths the module adds and the shared libraries of its programs are
checked. Nothing is written and nothing of the module is started, with one
exception: ``ldd`` asks the dynamic loader about each program, and the
loader of a hostile program can run code. Check modules you would also load.
``ldd`` itself is found before the module is loaded and gets the environment
of the caller with only the library path of the module added, so the module
decides neither which ``ldd`` runs nor what is preloaded into it.
"""

from __future__ import annotations

import argparse
import ast
import dataclasses
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from ebkit.config import REPO_ROOT, ConfigError, build_env, load_config
from ebkit.robot import child_env
from ebkit.text import clip, escape

EXIT_PROBLEM = 1
EXIT_ERROR = 2
DEFAULT_MAX_FILES = 200
DEFAULT_TIMEOUT = 120
LDD_TIMEOUT = 30
MAX_LISTED = 20
MAX_MESSAGES = 10
ELF_MAGIC = b"\x7fELF"
MODULE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*(/[A-Za-z0-9][A-Za-z0-9._+-]*)*")
# How EasyBuild spells a software name inside $EBROOT... and $EBVERSION...
NAME_CHARACTERS = {"+": "PLUS", "-": "MIN", ".": ""}
PATH_VARIABLES = (
    "PATH",
    "LD_LIBRARY_PATH",
    "LIBRARY_PATH",
    "CPATH",
    "MANPATH",
    "PKG_CONFIG_PATH",
    "CMAKE_PREFIX_PATH",
    "PYTHONPATH",
)
NOT_FOUND = re.compile(r"^\s*(?P<name>\S+) => not found")
RESOLVED = re.compile(r"^\s*(?P<name>\S+) => (?P<path>/\S+) \(0x[0-9a-f]+\)")
SYSTEM_DIRS = ("/lib", "/lib64", "/usr/lib", "/usr/lib64")
# The C library and what ships with it are taken from the system by design.
C_LIBRARY = re.compile(
    r"(libc|libm|libdl|libpthread|librt|libutil|libresolv|libnsl|libanl|libmvec"
    r"|libBrokenLocale|libthread_db|libnss_\w+|ld-linux[\w-]*)\.so\b"
)


@dataclass(frozen=True)
class LmodAnswer:
    """What the code printed by Lmod does to the environment.

    ``ok`` is the status Lmod reported, or ``None`` if it reported none.
    ``skipped`` counts statements that are not a plain change of a variable.
    """

    env: dict[str, str]
    ok: bool | None
    skipped: int


@dataclass
class Report:
    """The result of checking one module."""

    module: str
    status: str = "failed"
    loaded: bool = False
    messages: list[str] = field(default_factory=list)
    prefix: str | None = None
    root_variable: str = ""
    version: str | None = None
    missing_paths: list[tuple[str, str]] = field(default_factory=list)
    checked: int = 0
    truncated: bool = False
    max_files: int = DEFAULT_MAX_FILES
    unresolved: dict[str, list[str]] = field(default_factory=dict)
    system: dict[str, list[str]] = field(default_factory=dict)


class _Refused(Exception):
    """The check cannot be made."""


def main(
    argv: Sequence[str],
    environ: Mapping[str, str],
    repo_root: Path = REPO_ROOT,
) -> int:
    """Run eb-check-module with ``argv`` and return its exit code."""
    args = _build_parser().parse_args(argv)
    try:
        if not MODULE_NAME.fullmatch(args.module):
            raise _Refused(f"not a module name: {args.module}")
        config = load_config(repo_root, environ)
        env = child_env({**environ, **build_env(config)})
        report = check(args.module, env, args.max_files, args.timeout)
    except (ConfigError, OSError, _Refused) as exc:
        print(escape(f"eb-check-module: {exc}"), file=sys.stderr)
        return EXIT_ERROR
    if args.json:
        print(json.dumps(dataclasses.asdict(report), indent=2))
    else:
        print(render_text(report))
    return 0 if report.status in ("ok", "partial") else EXIT_PROBLEM


def check(module: str, env: Mapping[str, str], max_files: int, timeout: int) -> Report:
    """Load ``module`` on top of ``env`` and check what it installed."""
    report = Report(module, root_variable=root_variable(module), max_files=max_files)
    lmod = env.get("LMOD_CMD")
    if not lmod:
        raise _Refused("Lmod was not found: LMOD_CMD is not set in this shell")
    ldd = shutil.which("ldd", path=env.get("PATH", ""))
    if ldd is None:
        raise _Refused("the 'ldd' command was not found")
    answer, report.messages = _ask_lmod(lmod, module, env, timeout)
    # Lmod that reports no status has loaded the module if it changed anything.
    report.loaded = answer.ok or (answer.ok is None and answer.env != dict(env))
    if not report.loaded:
        return report
    loaded = child_env(answer.env)
    report.prefix = loaded.get(report.root_variable)
    report.version = loaded.get(report.root_variable.replace("ROOT", "VERSION", 1))
    if report.prefix is None:
        report.status = "partial"
        return report
    prefix = Path(report.prefix)
    report.missing_paths = _missing_paths(prefix, env, loaded)
    for number, path in enumerate(_elf_files(prefix)):
        if number == max_files:
            report.truncated = True
            break
        report.checked += 1
        _check_libraries(ldd, path, prefix, _ldd_env(env, loaded), report)
    bad = not prefix.is_dir() or report.missing_paths or report.unresolved
    report.status = "problems" if bad else "partial" if report.truncated else "ok"
    return report


def root_variable(module: str) -> str:
    """Return the variable EasyBuild sets to the install prefix of a module."""
    name = module.split("/", 1)[0].upper()
    return "EBROOT" + "".join(NAME_CHARACTERS.get(char, char) for char in name)


def parse_lmod(text: str, env: Mapping[str, str]) -> LmodAnswer:
    """Apply the Python code printed by Lmod to ``env`` without running it.

    Only ``os.environ[NAME] = "text"``, ``del os.environ[NAME]`` and the
    status line are understood; anything else is counted and left alone.
    """
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return LmodAnswer(dict(env), False, 0)
    result = dict(env)
    ok: bool | None = None
    skipped = 0
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
            name = _environ_key(target)
            if isinstance(value, ast.Constant):
                if name is not None and isinstance(value.value, str):
                    result[name] = value.value
                    continue
                if _is_status(target) and isinstance(value.value, bool):
                    ok = value.value
                    continue
        if isinstance(node, ast.Delete):
            names = [_environ_key(target) for target in node.targets]
            if all(name is not None for name in names):
                for name in names:
                    result.pop(name or "", None)
                continue
        skipped += 1
    return LmodAnswer(result, ok, skipped)


def render_text(report: Report) -> str:
    """Return the digest of a check as text."""
    lines = [f"module: {report.module}"]
    lines.append(f"load: {'ok' if report.loaded else 'failed'}")
    lines += [f"  {clip(escape(message))}" for message in report.messages]
    if report.loaded and report.prefix is None:
        lines.append(f"install prefix: unknown ({report.root_variable} is not set)")
    if report.prefix is not None:
        there = "" if Path(report.prefix).is_dir() else " (does not exist)"
        lines.append(f"install prefix: {escape(report.prefix)}{there}")
        if report.version:
            lines.append(f"version: {escape(report.version)}")
        left_out = f", more were left out (--max-files {report.max_files})"
        lines.append(
            f"binaries: {report.checked} checked{left_out if report.truncated else ''}"
        )
    if report.missing_paths:
        lines.append(f"paths that do not exist ({len(report.missing_paths)}):")
        lines += _listed(f"{name}: {path}" for name, path in report.missing_paths)
    if report.unresolved:
        lines.append(f"unresolved libraries ({len(report.unresolved)} files):")
        lines += _listed(
            f"{path}: {', '.join(names)}" for path, names in report.unresolved.items()
        )
    if report.system:
        lines.append(f"libraries taken from the system ({len(report.system)}):")
        lines += _listed(
            f"{Path(path).name} ({Path(path).parent}), {_files(len(users))}"
            for path, users in report.system.items()
        )
    lines.append(f"result: {report.status}")
    return "\n".join(lines)


def _files(count: int) -> str:
    return f"{count} file{'' if count == 1 else 's'}"


def _listed(items: Iterator[str]) -> list[str]:
    """Indent and escape ``items`` and cut the list at ``MAX_LISTED``."""
    every = [f"  {clip(escape(item))}" for item in items]
    if len(every) <= MAX_LISTED:
        return every
    return [*every[:MAX_LISTED], f"  ... and {len(every) - MAX_LISTED} more"]


def _environ_key(node: ast.expr) -> str | None:
    """Return NAME if ``node`` is ``os.environ[NAME]`` with a literal name."""
    if not isinstance(node, ast.Subscript):
        return None
    holder, key = node.value, node.slice
    if not (
        isinstance(holder, ast.Attribute)
        and holder.attr == "environ"
        and isinstance(holder.value, ast.Name)
        and holder.value.id == "os"
    ):
        return None
    if isinstance(key, ast.Constant) and isinstance(key.value, str):
        return key.value
    return None


def _is_status(node: ast.expr) -> bool:
    return isinstance(node, ast.Name) and node.id == "_mlstatus"


def _ask_lmod(
    lmod: str, module: str, env: Mapping[str, str], timeout: int
) -> tuple[LmodAnswer, list[str]]:
    """Have Lmod load ``module`` and return its answer and its messages."""
    try:
        with tempfile.TemporaryDirectory(prefix="eb-kit-") as directory:
            done = subprocess.run(
                [lmod, "python", "load", module],
                env=dict(env),
                cwd=directory,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
    except FileNotFoundError:
        raise _Refused(f"Lmod was not found: {lmod}") from None
    except subprocess.TimeoutExpired:
        raise _Refused(f"Lmod did not finish in {timeout} s (see --timeout)") from None
    messages = [line for line in done.stderr.splitlines() if line.strip()]
    return parse_lmod(done.stdout, env), messages[:MAX_MESSAGES]


def _missing_paths(
    prefix: Path, before: Mapping[str, str], after: Mapping[str, str]
) -> list[tuple[str, str]]:
    """Return the entries below ``prefix`` the module added that do not exist."""
    missing = []
    for name in PATH_VARIABLES:
        old = set(before.get(name, "").split(os.pathsep))
        for entry in after.get(name, "").split(os.pathsep):
            below = entry == str(prefix) or entry.startswith(f"{prefix}{os.sep}")
            if entry not in old and below and not os.path.isdir(entry):
                missing.append((name, entry))
    return missing


def _elf_files(prefix: Path) -> Iterator[Path]:
    """Yield the programs and shared libraries below ``prefix``, in order."""
    for top, dirs, files in os.walk(prefix):
        dirs.sort()
        for name in sorted(files):
            path = Path(top, name)
            if path.is_symlink() or not path.is_file():
                continue
            try:
                with path.open("rb") as handle:
                    magic = handle.read(len(ELF_MAGIC))
            except OSError:
                continue
            if magic == ELF_MAGIC:
                yield path


def _ldd_env(before: Mapping[str, str], loaded: Mapping[str, str]) -> dict[str, str]:
    """Return the caller's environment with the library path of the module.

    Nothing else the module set reaches ``ldd``: not its ``PATH``, and not a
    variable that makes a shell or the loader read a file of its choice.
    """
    env = dict(before)
    entries = loaded.get("LD_LIBRARY_PATH", "").split(os.pathsep)
    absolute = [entry for entry in entries if os.path.isabs(entry)]
    env.pop("LD_LIBRARY_PATH", None)
    if absolute:
        env["LD_LIBRARY_PATH"] = os.pathsep.join(absolute)
    return env


def _check_libraries(
    ldd: str, path: Path, prefix: Path, env: Mapping[str, str], report: Report
) -> None:
    """Record the libraries of ``path`` that are missing or from the system."""
    try:
        with tempfile.TemporaryDirectory(prefix="eb-kit-") as directory:
            done = subprocess.run(
                [ldd, str(path)],
                env=dict(env),
                cwd=directory,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                encoding="utf-8",
                errors="replace",
                timeout=LDD_TIMEOUT,
                check=False,
            )
    except subprocess.TimeoutExpired:
        return
    relative = str(path.relative_to(prefix))
    for line in done.stdout.splitlines():
        missing = NOT_FOUND.match(line)
        if missing:
            report.unresolved.setdefault(relative, []).append(missing.group("name"))
            continue
        found = RESOLVED.match(line)
        if found and _from_system(found.group("path")):
            report.system.setdefault(found.group("path"), []).append(relative)


def _from_system(path: str) -> bool:
    """Whether ``path`` is a system library other than the C library."""
    library = Path(path)
    return str(library.parent) in SYSTEM_DIRS and not C_LIBRARY.match(library.name)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eb-check-module",
        description="Load an installed module and check its paths and libraries.",
    )
    parser.add_argument("module", help="a module name, such as zlib/1.3.1")
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument(
        "--max-files",
        type=int,
        default=DEFAULT_MAX_FILES,
        help=f"programs and libraries to check (default: {DEFAULT_MAX_FILES})",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT,
        help=f"seconds allowed for Lmod (default: {DEFAULT_TIMEOUT})",
    )
    return parser
