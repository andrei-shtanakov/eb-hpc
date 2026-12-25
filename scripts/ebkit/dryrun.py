"""Dry runs of EasyBuild for one easyconfig, reduced to a short digest.

Two commands are run with the kit environment: ``eb --dry-run --robot`` for
the status of the dependencies and ``eb --extended-dry-run`` for the plan of
the installation. Their complete output goes to files; the digest names them.

EasyBuild executes the easyconfig to parse it, and its output is untrusted
text: it is only read here, shortened and escaped.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ebkit.cli import checked_env
from ebkit.config import REPO_ROOT, ConfigError, load_config
from ebkit.robot import EASYCONFIG_NAME
from ebkit.text import clip, escape

EXIT_PROBLEM = 1
EXIT_ERROR = 2
DEFAULT_TIMEOUT = 900
MAX_LISTED = 20
OUTPUT_SUBDIR = "dryrun"
STRICT_FLAG = "--disable-extended-dry-run-ignore-errors"
INSTALLED = "x"

DEP_LINE = re.compile(
    r"^\s*\* \[(?P<mark>.)\] (?P<path>\S+) \(module: (?P<module>.+)\)$"
)
ERROR_LINE = re.compile(r"^ERROR: (?P<message>.+)$")
FAILED_LINE = re.compile(
    r"^== FAILED: Installation ended unsuccessfully: (?P<message>.+?)"
    r"(?: \(took [^()]*\))?$"
)
COMPLETED_LINE = re.compile(r"^== COMPLETED: Installation ended successfully")
EASYBLOCK_LINE = re.compile(r"^\*\*\* DRY RUN using '(?P<name>[^']+)' easyblock")
PREFIX_LINE = re.compile(r"^\s*>> installation prefix: (?P<path>.+)$")
DOWNLOAD_LINE = re.compile(r"^\s*\* (?P<name>\S+) will be downloaded to (?P<path>.+)$")
METHOD_LINE = re.compile(r"^\[(?P<name>\w+) method\]$")
IGNORED_LINE = re.compile(r"^!!! WARNING: ignoring error (?P<message>.+)$")
FULL_LOGS = re.compile(
    r"^== Results of the build can be found in the log file\(s\) (?P<logs>.+)$"
)
INSTALLATION_FAILED = re.compile(r"^Installation of \S+ failed: ")
UNREADABLE = re.compile(r"Failed to read (?P<path>\S+): \[Errno 2\]")
# The dry run installs below a temporary root; the real prefix follows it.
FAKE_ROOT = re.compile(r"^.*?/__ROOT__(?=/)")
# With RPATH linking EasyBuild writes compiler wrapper scripts to its temporary
# directory and makes them executable. A dry run skips the writing, so the
# chmod finds no file. Seen with EasyBuild 5.4.0 on every easyconfig.
MISSING_RPATH_WRAPPER = re.compile(
    r"Failed to chmod/chown several paths: \[(?P<paths>[^\]]*)\]"
    r" \(last error: \[Errno 2\] "
)
RPATH_WRAPPER_PATH = re.compile(r"'[^']*/rpath_wrappers/[^']*'")
SIDE_EFFECT = "side-effect"
# What a dry run cannot check. Each was seen with EasyBuild 5.4.0 on
# easyconfigs that build fine; the step it names stays unchecked.
LIMIT = "limit"
LIMITS: tuple[tuple[re.Pattern[str], str], ...] = (
    # A Python error inside EasyBuild: a command that was not run gave no output.
    (re.compile(r".*\bNoneType\b"), ""),
    (
        re.compile(r"\d+\.\d+% of permissions/owner operations failed "),
        "nothing was installed, so there is nothing to set permissions on",
    ),
    (
        re.compile(r"\S+ module is not loaded, this should never happen"),
        "no module is generated in a dry run",
    ),
    (
        re.compile(r"Failed to read checksums\.json: \[Errno 2\] "),
        "the optional checksums.json is not looked up in a dry run;"
        " the rest of the step was not planned",
    ),
)
MISSING_MODULE = re.compile(
    r"Can't get value from a non-existing module (?P<module>\S+)$"
)
LOADED_MODULE = re.compile(
    r"Module is already loaded \(EBROOT\w+ is set\), installation cannot continue\.$"
)
LOADED_NOTE = (
    "the module of this software is loaded in this shell; not a fault of the easyconfig"
)
LOADED_HINT = (
    "EasyBuild does not install software whose module is loaded; a build from"
    " this shell would stop the same way. Unload it first (module unload"
    " <name>) or run the check from a shell without it"
)
TARGET_STATES = {"x": "already installed", " ": "not installed"}
SIDE_EFFECT_NOTE = "RPATH wrapper scripts are not created in a dry run"
NOT_DOWNLOADED = (
    "the sources are not downloaded yet, and a dry run does not download them;"
    " fetch them first: eb-kit run -- eb <easyconfig> --fetch"
)


@dataclass(frozen=True)
class Dependency:
    """One line of the dependency status list."""

    mark: str
    module: str
    easyconfig: str


@dataclass(frozen=True)
class Deps:
    """What ``eb --dry-run --robot`` said."""

    status: str
    total: int = 0
    installed: int = 0
    missing: tuple[Dependency, ...] = ()
    error: str | None = None
    target: Dependency | None = None


@dataclass(frozen=True)
class IgnoredError:
    """An error that the extended dry run turned into a warning."""

    method: str | None
    message: str
    kind: str = "error"
    note: str = ""


@dataclass(frozen=True)
class Plan:
    """What ``eb --extended-dry-run`` said."""

    status: str
    easyblocks: tuple[str, ...] = ()
    install_prefix: str | None = None
    to_download: tuple[str, ...] = ()
    ignored: tuple[IgnoredError, ...] = ()
    error: str | None = None
    hint: str | None = None
    full_logs: tuple[str, ...] = ()


class _Refused(Exception):
    """The run cannot start; the message says why."""


def main(
    argv: Sequence[str],
    environ: Mapping[str, str],
    repo_root: Path = REPO_ROOT,
) -> int:
    """Run eb-dryrun with ``argv`` and return its exit code."""
    args = _build_parser().parse_args(argv)
    try:
        target = _target(args.easyconfig)
        config = load_config(repo_root, environ)
        env = {**environ, **checked_env(config)}
        outdir = _private_dir(config.logdir / OUTPUT_SUBDIR)
        name = Path(target).name
        named: str = name
        outputs: dict[str, str] = {}

        def run(kind: str, *options: str) -> tuple[str, int]:
            text, code = _run_eb([target, *options], env, args.timeout)
            saved = outdir / f"{name}.{kind}.txt"
            _save(saved, text)
            outputs[kind] = str(saved)
            return text, code

        deps = parse_deps(*run("deps", "--dry-run", "--robot"), target=named)
        plan = None
        if deps.status != "failed":
            strict = (STRICT_FLAG,) if args.strict else ()
            plan = parse_plan(
                *run("plan", "--extended-dry-run", *strict),
                missing=[dep.module for dep in deps.missing],
            )
    except (ConfigError, OSError, _Refused) as exc:
        print(f"eb-dryrun: {exc}", file=sys.stderr)
        return EXIT_ERROR
    if args.json:
        data = {
            "easyconfig": name,
            "deps": dataclasses.asdict(deps),
            "plan": dataclasses.asdict(plan) if plan else None,
            "outputs": outputs,
        }
        print(json.dumps(data, indent=2))
    else:
        print(render_text(name, deps, plan, outputs))
    passed = plan is not None and plan.status in ("ok", "partial")
    return 0 if passed else EXIT_PROBLEM


def parse_deps(text: str, exit_code: int, target: str | None = None) -> Deps:
    """Read the status list printed by ``eb --dry-run --robot``.

    The list ends with the easyconfig itself; when ``target`` names it, that
    entry is reported apart from the dependencies.
    """
    found = [
        Dependency(m.group("mark"), m.group("module"), Path(m.group("path")).name)
        for m in map(DEP_LINE.match, text.split("\n"))
        if m
    ]
    error = _last_error(text)
    if error or exit_code:
        return Deps("failed", error=error or f"eb ended with exit code {exit_code}")
    if not found:
        return Deps("unknown")
    own = found[-1] if found[-1].easyconfig == target else None
    if own:
        found = found[:-1]
    missing = tuple(dep for dep in found if dep.mark != INSTALLED)
    return Deps("ok", len(found), len(found) - len(missing), missing, target=own)


def parse_plan(text: str, exit_code: int, missing: Sequence[str] = ()) -> Plan:
    """Read the output of ``eb --extended-dry-run``.

    Ignored errors decide the status. A real one makes the plan
    ``errors-ignored``: the installation would stop there. A known limit of
    the dry run makes it ``partial``: the step was not checked. ``missing``
    names the dependency modules that are not installed yet; an error about
    one of them is such a limit.
    """
    easyblocks: list[str] = []
    downloads: dict[str, str] = {}
    ignored: list[IgnoredError] = []
    full_logs: list[str] = []
    prefix = failure = method = None
    completed = False
    for line in text.split("\n"):
        line = line.rstrip("\r")
        match = METHOD_LINE.match(line)
        if match:
            method = match.group("name")
        match = EASYBLOCK_LINE.match(line)
        if match:
            easyblocks.append(match.group("name"))
        match = PREFIX_LINE.match(line)
        if match and prefix is None:
            prefix = FAKE_ROOT.sub("", match.group("path"))
        match = DOWNLOAD_LINE.match(line)
        if match:
            downloads[match.group("path")] = match.group("name")
        match = IGNORED_LINE.match(line)
        if match:
            ignored.append(_ignored(method, match.group("message"), missing))
        match = FAILED_LINE.match(line)
        if match and failure is None:
            failure = clip(match.group("message"), 1000)
        match = FULL_LOGS.match(line)
        if match:
            full_logs.extend(re.split(r"[,\s]+", match.group("logs").strip()))
        completed = completed or bool(COMPLETED_LINE.match(line))

    error = failure or _last_error(text)
    if error:
        error = INSTALLATION_FAILED.sub("", error)
    elif exit_code:
        error = f"eb ended with exit code {exit_code}"
    if error:
        status = "failed"
    elif any(item.kind == "error" for item in ignored):
        status = "errors-ignored"
    elif any(item.kind == LIMIT for item in ignored):
        status = "partial" if completed else "unknown"
    else:
        status = "ok" if completed else "unknown"
    messages = [error or "", *(item.message for item in ignored)]
    return Plan(
        status=status,
        easyblocks=tuple(dict.fromkeys(easyblocks)),
        install_prefix=prefix,
        to_download=tuple(downloads.values()),
        ignored=tuple(ignored),
        error=error,
        hint=_hint(ignored, messages, downloads),
        full_logs=tuple(dict.fromkeys(full_logs)),
    )


def render_text(
    easyconfig: str, deps: Deps, plan: Plan | None, outputs: Mapping[str, str]
) -> str:
    """Render the digest as short plain text."""
    lines = [f"easyconfig: {easyconfig}"]
    if deps.status == "ok":
        if deps.target:
            state = TARGET_STATES.get(deps.target.mark, f"marked [{deps.target.mark}]")
            lines.append(f"target: {deps.target.module}, {state}")
        lines.append(
            f"dependencies: {deps.total} in total, {deps.installed} installed,"
            f" {len(deps.missing)} to build"
            if deps.total
            else "dependencies: none"
        )
        lines += _listed(
            f"[{dep.mark}] {dep.module} ({dep.easyconfig})" for dep in deps.missing
        )
    else:
        lines.append(f"dependencies: {deps.status}")
        if deps.error:
            lines.append(f"error: {deps.error}")
    if plan:
        lines.append(f"plan: {plan.status}")
        fields = [
            ("easyblock", ", ".join(plan.easyblocks)),
            ("install prefix", plan.install_prefix),
            ("error", plan.error),
        ]
        lines += [f"{key}: {value}" for key, value in fields if value]
        for kind, title in (
            ("error", "ignored errors"),
            (LIMIT, "steps the dry run could not check"),
            (SIDE_EFFECT, "side effects of the dry run, not errors"),
        ):
            items = [item for item in plan.ignored if item.kind == kind]
            if items:
                lines.append(f"{title} ({len(items)}):")
                lines += _listed(map(_shown, items))
        if plan.to_download:
            lines.append(f"to download ({len(plan.to_download)}):")
            lines += _listed(plan.to_download)
        if plan.hint:
            lines.append(f"hint: {plan.hint}")
        if plan.full_logs:
            lines.append(f"eb log: {' '.join(plan.full_logs)}")
    lines += [f"full output ({kind}): {path}" for kind, path in outputs.items()]
    return "\n".join(clip(escape(line), 1200) for line in lines)


def _ignored(method: str | None, message: str, missing: Sequence[str]) -> IgnoredError:
    """Classify an ignored error; what is not recognised stays an error."""
    text = clip(message, 1000)
    match = MISSING_RPATH_WRAPPER.match(message)
    paths = [p.strip() for p in match.group("paths").split(",")] if match else []
    if paths and all(RPATH_WRAPPER_PATH.fullmatch(p) for p in paths):
        if method == "prepare_step":
            return IgnoredError(method, text, SIDE_EFFECT, SIDE_EFFECT_NOTE)
    match = MISSING_MODULE.match(message)
    if match and match.group("module") in missing:
        note = f"dependency {match.group('module')} is not installed yet"
        return IgnoredError(method, text, LIMIT, note)
    for pattern, note in LIMITS:
        if pattern.match(message):
            return IgnoredError(method, text, LIMIT, note)
    if LOADED_MODULE.match(message):
        return IgnoredError(method, text, note=LOADED_NOTE)
    return IgnoredError(method, text)


def _hint(
    ignored: Sequence[IgnoredError],
    messages: Sequence[str],
    downloads: Mapping[str, str],
) -> str | None:
    """Return the advice that fits the errors of a plan, if there is one."""
    if any(item.note == LOADED_NOTE for item in ignored):
        return LOADED_HINT
    return NOT_DOWNLOADED if _reads_a_download(messages, downloads) else None


def _shown(item: IgnoredError) -> str:
    """Render one ignored error: its explanation, or else its own text."""
    method = item.method or "?"
    if item.kind == SIDE_EFFECT:
        return f"[{method}] {item.note}"
    return f"[{method}] {item.message}" + (f" ({item.note})" if item.note else "")


def _listed(items: Iterable[str]) -> list[str]:
    """Indent ``items`` and replace those past the limit by their count."""
    everything = list(items)
    lines = [f"  {item}" for item in everything[:MAX_LISTED]]
    if len(everything) > MAX_LISTED:
        lines.append(f"  ... {len(everything) - MAX_LISTED} more")
    return lines


def _last_error(text: str) -> str | None:
    """Return the message of the last ``ERROR:`` line, if any."""
    matches = [m for m in map(ERROR_LINE.match, text.split("\n")) if m]
    return clip(matches[-1].group("message").rstrip("\r"), 1000) if matches else None


def _reads_a_download(messages: Sequence[str], downloads: Mapping[str, str]) -> bool:
    """Tell whether an error is about a file that was only planned to be fetched."""
    for message in messages:
        match = UNREADABLE.search(message)
        if match and match.group("path") in downloads:
            return True
    return False


def _target(easyconfig: str) -> str:
    """Return what to hand to ``eb``: a full path or a bare easyconfig name."""
    path = Path(easyconfig)
    if path.suffix == ".eb" and path.is_file():
        return str(path.resolve())
    if EASYCONFIG_NAME.fullmatch(easyconfig):
        return easyconfig
    raise _Refused(
        f"not an easyconfig file or name: {escape(easyconfig)!r}"
        " (expected an existing *.eb file or a bare NAME.eb)"
    )


def _private_dir(path: Path) -> Path:
    """Create ``path`` for the current user only; refuse anything else there.

    The log directory may lie on a shared file system, so a link or a
    directory of another user in this place must not receive the output.
    """
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode):
        raise _Refused(f"{path} is a symbolic link; remove it")
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise _Refused(f"{path} is not a directory of the current user")
    os.chmod(path, 0o700)
    return path


def _save(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` through a new private file, replacing a link."""
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".eb-dryrun-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _run_eb(
    arguments: Sequence[str], env: Mapping[str, str], timeout: int
) -> tuple[str, int]:
    """Run ``eb`` and return its combined output and exit code."""
    try:
        done = subprocess.run(
            ["eb", *arguments],
            env=dict(env),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        raise _Refused("the 'eb' command was not found; load EasyBuild") from None
    except subprocess.TimeoutExpired:
        raise _Refused(f"eb did not finish in {timeout} s (see --timeout)") from None
    return done.stdout.decode("utf-8", errors="replace"), done.returncode


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eb-dryrun",
        description="Check an easyconfig with EasyBuild dry runs; print a digest.",
    )
    parser.add_argument("easyconfig", help="an *.eb file, or a name in the robot paths")
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument(
        "--strict",
        action="store_true",
        help=f"stop the plan at the first error ({STRICT_FLAG})",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT,
        help=f"seconds allowed for each eb call (default: {DEFAULT_TIMEOUT})",
    )
    return parser
