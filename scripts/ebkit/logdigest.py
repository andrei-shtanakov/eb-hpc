"""Condense an EasyBuild log, or the terminal output of ``eb``, into a digest.

The digest names the failed step, the error and the failed shell command with
a short excerpt of its output, so that nobody has to read the whole log.
Log content is untrusted data: it is reported, never executed.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ebkit.config import REPO_ROOT, ConfigError, load_config
from ebkit.text import clip as _clip
from ebkit.text import escape as _escape

DEFAULT_CONTEXT = 10
DEFAULT_MAX_LINES = 60
EXIT_ERROR = 2

LOG_LINE = re.compile(
    r"^== \d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d+ \S+:\d+ (?P<level>[A-Z]+) (?P<head>.*)$"
)
TERMINAL_LINE = re.compile(r"^(?:== |(?P<level>ERROR|WARNING): )(?P<head>.*)$")
ERROR_PREFIXES = (
    re.compile(r"^EasyBuild encountered an error: "),
    re.compile(r"^FAILED: Installation ended unsuccessfully(?: \([^)]*\))?: "),
    re.compile(r"^Installation of \S+ failed: "),
)
ERROR_LOCATION = re.compile(r" \(at (?P<at>\S+:\d+ in \S+)\)$")
TOOK = re.compile(r" \(took [^)]*\)$")
RUNNING_COMMAND = re.compile(r"^Running (?:[a-z]+ )*command in (?P<dir>.*):$")
COMMAND_FAILED = re.compile(r"FAILED \(exit code (?P<code>\d+)\)$")
STARTING_STEP = re.compile(r"^Starting (?P<step>\S+) step$")
RUNNING_METHOD = re.compile(
    r"^Running method (?P<method>\S+) part of step (?P<step>\S+)$"
)
CLOSING_LOG = re.compile(r"^Closing log for application name (\S+) version (\S+)$")
FULL_LOGS = re.compile(r"^Results of the build can be found in the log file\(s\) (.+)$")
EASYCONFIG = re.compile(
    r"Installation of (\S+\.eb) failed|build environment for (\S+\.eb)"
    r"|processing EasyBuild easyconfig (\S+\.eb)"
)
EB_VERSION = re.compile(
    r"^This is EasyBuild (\S+)|'easybuild-framework_version', '([^']+)'"
)
SUCCESS = re.compile(r"^COMPLETED: Installation ended successfully|^Build stats: ")
FAILURE = re.compile(r"^FAILED: Installation ended unsuccessfully")
DETAIL = re.compile(r"^\s*(?P<key>.+?)\s+->\s+(?P<value>.*)$")
ERROR_IN_OUTPUT = re.compile(
    r"\b[Ee]rror\b[: ]|\w+Error:|\*\*\* .*Error \d+|undefined reference|\bfatal\b"
    r"|No such file or directory|cannot find -l|Traceback \(most recent call last\)"
    r"|Segmentation fault|CMake Error|command not found"
)


NEWEST_NOTE = "newest in the log directory; it may belong to another build"


@dataclass(frozen=True)
class FailedCommand:
    """A shell command that EasyBuild reported as failed.

    ``excerpt_start`` counts lines of the command's output; ``excerpt_log_line``
    is the line of the log where the excerpt starts, 0 when it is not known.
    """

    command: str
    work_dir: str
    exit_code: int | None
    output_lines: int
    excerpt: tuple[str, ...]
    excerpt_start: int
    excerpt_log_line: int = 0
    out_file: str | None = None
    cmd_sh: str | None = None


@dataclass(frozen=True)
class Digest:
    """What a log says about one EasyBuild run."""

    status: str
    source: str | None = None
    eb_version: str | None = None
    easyconfig: str | None = None
    name: str | None = None
    version: str | None = None
    toolchain: str | None = None
    failed_step: str | None = None
    failed_method: str | None = None
    error: str | None = None
    error_location: str | None = None
    command: FailedCommand | None = None
    full_logs: tuple[str, ...] = ()


@dataclass
class _Record:
    level: str | None
    head: str
    body: list[str]
    line: int = 0


def main(
    argv: Sequence[str],
    environ: Mapping[str, str],
    repo_root: Path = REPO_ROOT,
) -> int:
    """Run eb-log-digest with ``argv`` and return its exit code."""
    args = _build_parser().parse_args(argv)
    try:
        source, text = _read_source(args.log, environ, repo_root)
    except (ConfigError, OSError) as exc:
        print(f"eb-log-digest: {exc}", file=sys.stderr)
        return EXIT_ERROR
    digest = dataclasses.replace(parse_log(text, args.context), source=source)
    if args.json:
        print(json.dumps(dataclasses.asdict(digest), indent=2))
        return 0
    if args.log is None:
        digest = dataclasses.replace(digest, source=f"{source} ({NEWEST_NOTE})")
    print(render_text(digest, args.max_lines))
    return 0


def parse_log(text: str, context: int = DEFAULT_CONTEXT) -> Digest:
    """Build a digest from an EasyBuild log or from terminal output of ``eb``.

    ``context`` is the number of output lines kept on each side of the first
    line of a failed command's output that looks like an error.
    """
    found: dict[str, str | None] = {}
    full_logs: list[str] = []
    step: str | None = None
    method: str | None = None
    running: _Record | None = None
    command: FailedCommand | None = None
    failed = succeeded = False

    # Only a newline ends a line: other separators may hide forged records.
    for record in _records(line.rstrip("\r") for line in text.split("\n")):
        head = record.head
        _note(found, "eb_version", EB_VERSION.search(head))
        _note(found, "easyconfig", EASYCONFIG.search(head), basename=True)
        if head.startswith("Template values: "):
            for key in ("name", "version", "toolchain_name", "toolchain_version"):
                _note(found, key, re.search(rf"(?:: |, ){key}='([^']*)'", head))
        closing = CLOSING_LOG.match(head)
        if closing:
            found.setdefault("name", closing.group(1))
            found.setdefault("version", closing.group(2))
        logs = FULL_LOGS.match(head)
        if logs:
            full_logs.extend(re.split(r"[,\s]+", logs.group(1).strip()))
        succeeded = succeeded or bool(SUCCESS.match(head))

        is_error = record.level == "ERROR" or bool(FAILURE.match(head))
        if "error" in found:
            continue  # everything about the first error is already known
        if RUNNING_COMMAND.match(head):
            running = record
        elif COMMAND_FAILED.search(head):
            command = _command_from_log(running, record, context)
        elif STARTING_STEP.match(head):
            step, method = head.split()[1], None
        elif RUNNING_METHOD.match(head):
            method, step = head.split()[2], head.split()[-1]
        if is_error:
            failed = True
            found["error"], found["error_location"] = _clean_error(head)
            found["failed_step"], found["failed_method"] = step, method
            command = _command_from_terminal(record, context) or command

    return Digest(
        status="failed" if failed else "success" if succeeded else "unknown",
        eb_version=found.get("eb_version"),
        easyconfig=found.get("easyconfig"),
        name=found.get("name"),
        version=found.get("version"),
        toolchain=_toolchain(found),
        failed_step=found.get("failed_step"),
        failed_method=found.get("failed_method"),
        error=found.get("error"),
        error_location=found.get("error_location"),
        command=command if failed else None,
        full_logs=tuple(dict.fromkeys(full_logs)),
    )


def render_text(digest: Digest, max_lines: int = DEFAULT_MAX_LINES) -> str:
    """Render ``digest`` as short plain text of at most ``max_lines`` lines."""
    command = digest.command
    software = " ".join(filter(None, (digest.name, digest.version)))
    step = digest.failed_step
    if step and digest.failed_method:
        step = f"{step} ({digest.failed_method})"
    fields: list[tuple[str, object]] = [
        ("log", digest.source),
        ("status", digest.status),
        ("easybuild", digest.eb_version),
        ("easyconfig", digest.easyconfig),
        ("software", software),
        ("toolchain", digest.toolchain),
        ("step", step),
        ("error", digest.error),
        ("at", digest.error_location),
        ("full log", " ".join(digest.full_logs)),
    ]
    if command:
        fields += [
            ("command", command.command),
            ("exit code", command.exit_code),
            ("work dir", command.work_dir),
            ("output file", command.out_file),
            ("shell script", command.cmd_sh),
        ]
    lines = [f"{key}: {value}" for key, value in fields if value not in (None, "")]
    if command and command.excerpt:
        last = command.excerpt_start + len(command.excerpt) - 1
        where = f"lines {command.excerpt_start}-{last} of {command.output_lines}"
        if command.excerpt_log_line:
            log_last = command.excerpt_log_line + len(command.excerpt) - 1
            where += (
                " of the command output;"
                f" lines {command.excerpt_log_line}-{log_last} of the log"
            )
        lines.append(f"output ({where}):")
        lines += [f"  | {line}" for line in command.excerpt]
    lines = [_clip(_escape(line)) for line in lines]
    if len(lines) > max_lines:
        omitted = len(lines) - max_lines + 1
        lines = lines[: max_lines - 1]
        lines.append(f"... {omitted} lines omitted (raise --max-lines)")
    return "\n".join(lines)


def find_latest_log(logdir: Path) -> Path | None:
    """Return the most recently modified ``*.log`` file below ``logdir``."""
    logs = [path for path in logdir.rglob("*.log") if path.is_file()]
    return max(logs, key=lambda path: path.stat().st_mtime, default=None)


def _read_source(
    log: str | None, environ: Mapping[str, str], repo_root: Path
) -> tuple[str, str]:
    """Return the name and the text of the log to digest."""
    if log == "-":
        return "<stdin>", sys.stdin.read()
    if log is None:
        logdir = load_config(repo_root, environ).logdir
        latest = find_latest_log(logdir)
        if latest is None:
            raise ConfigError(f"no *.log files in {logdir}")
        log = str(latest)
    return log, Path(log).read_text(encoding="utf-8", errors="replace")


def _records(lines: Iterable[str]) -> list[_Record]:
    """Group lines into records; a line that starts no record continues one.

    A log with timestamps starts records only at timestamped lines, so ordinary
    command output is not taken for a message of EasyBuild. Output that imitates
    the log format exactly cannot be told apart: the digest is a reading aid over
    untrusted text, not a verified record.
    """
    lines = list(lines)
    pattern = LOG_LINE if any(LOG_LINE.match(line) for line in lines) else TERMINAL_LINE
    records: list[_Record] = []
    for number, line in enumerate(lines, start=1):
        match = pattern.match(line)
        if match:
            record = _Record(match.group("level"), match.group("head"), [], number)
            records.append(record)
        elif records:
            records[-1].body.append(line)
    return records


def _note(
    found: dict[str, str | None],
    key: str,
    match: re.Match[str] | None,
    basename: bool = False,
) -> None:
    """Remember the first value found for ``key``."""
    if match is None or key in found:
        return
    value = next(group for group in match.groups() if group is not None)
    found[key] = os.path.basename(value) if basename else value


def _toolchain(found: Mapping[str, str | None]) -> str | None:
    name, version = found.get("toolchain_name"), found.get("toolchain_version")
    if not name:
        return None
    return name if name == "system" or not version else f"{name}-{version}"


def _clean_error(head: str) -> tuple[str, str | None]:
    """Strip the wrapping of EasyBuild from an error message."""
    location = ERROR_LOCATION.search(head)
    message = TOOK.sub("", ERROR_LOCATION.sub("", head))
    for prefix in ERROR_PREFIXES:
        message = prefix.sub("", message)
    return _clip(message, 1000), location.group("at") if location else None


def _command_from_log(
    running: _Record | None, failed: _Record, context: int
) -> FailedCommand:
    """Describe a failed command from the records of a timestamped log."""
    work_dir = ""
    command = ""
    if running:
        match = RUNNING_COMMAND.match(running.head)
        work_dir = match.group("dir") if match else ""
        command = " ".join(line.strip() for line in running.body if line.strip())
    output = failed.body[1:] if failed.body[:1] and "Output" in failed.body[0] else []
    while output and not output[-1].strip():
        output = output[:-1]
    start, excerpt = _excerpt(output, context)
    exit_code = COMMAND_FAILED.search(failed.head)
    return FailedCommand(
        command=command,
        work_dir=work_dir,
        exit_code=int(exit_code.group("code")) if exit_code else None,
        output_lines=len(output),
        excerpt=excerpt,
        excerpt_start=start,
        # The output follows the record's own line and the "Output" line.
        excerpt_log_line=failed.line + 1 + start if excerpt else 0,
    )


def _command_from_terminal(record: _Record, context: int) -> FailedCommand | None:
    """Describe a failed command from the 'Shell command failed!' block."""
    if record.head != "Shell command failed!":
        return None
    details: dict[str, str] = {}
    for line in record.body:
        match = DETAIL.match(line)
        if not match:
            break
        details[match.group("key").split(" (")[0]] = match.group("value")
    code = details.get("exit code", "")
    return FailedCommand(
        command=details.get("full command", ""),
        work_dir=details.get("working directory", ""),
        exit_code=int(code) if code.isdigit() else None,
        output_lines=0,
        excerpt=(),
        excerpt_start=0,
        out_file=details.get("output"),
        cmd_sh=details.get("interactive shell script"),
    )


def _excerpt(output: Sequence[str], context: int) -> tuple[int, tuple[str, ...]]:
    """Return the 1-based start line and the lines around the first error.

    Without a line that looks like an error, the end of the output is used.
    """
    if not output:
        return 0, ()
    first = next(
        (i for i, line in enumerate(output) if ERROR_IN_OUTPUT.search(line)), None
    )
    if first is None:
        begin = max(0, len(output) - 2 * context)
        end = len(output)
    else:
        begin = max(0, first - context)
        end = min(len(output), first + context + 1)
    return begin + 1, tuple(_clip(line) for line in output[begin:end])


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eb-log-digest",
        description="Summarise an EasyBuild log or the terminal output of eb.",
    )
    parser.add_argument(
        "log",
        nargs="?",
        help="log file, or '-' for stdin; default: newest *.log in the kit logdir",
    )
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument(
        "--context",
        type=int,
        default=DEFAULT_CONTEXT,
        help="output lines kept on each side of the first error (default: 10)",
    )
    parser.add_argument(
        "--max-lines",
        type=int,
        default=DEFAULT_MAX_LINES,
        help="upper limit for the text digest (default: 60)",
    )
    return parser
