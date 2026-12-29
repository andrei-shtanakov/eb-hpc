"""Check the knowledge base: frontmatter schema, links, duplicates, secrets.

Errors block a merge; warnings (orphan notes, expired reviews) do not unless
``--strict`` is given. Meant for pre-commit and CI.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ebkit.config import REPO_ROOT, ConfigError, load_config
from ebkit.notes import Field, Note, load_notes
from ebkit.text import escape

ERROR = "error"
WARNING = "warning"
EXIT_FINDINGS = 1
EXIT_ERROR = 2

TYPES = (
    "software",
    "issue",
    "recipe",
    "easyblock",
    "toolchain",
    "cluster",
    "decision",
    "moc",
)
STATUSES = ("draft", "built", "verified", "needs-review", "deprecated", "archived")
EB_MAJORS = (4, 5)
SCHEMA: Mapping[str, str] = {
    "type": "enum",
    "status": "enum",
    "software": "str",
    "version": "str",
    "versionsuffix": "str",
    "moduleclass": "str",
    "easyblock": "str",
    "eb_version": "str",
    "modules_tool": "str",
    "site_scope": "str",
    "signature": "str",
    "evidence": "str",
    "verified_by": "str",
    "supersedes": "str",
    "superseded_by": "str",
    "source_url": "str",
    "toolchain": "list",
    "cluster": "list",
    "arch": "list",
    "dependencies": "list",
    "related": "list",
    "tags": "list",
    "aliases": "list",
    "eb_major": "int_list",
    "gpu": "bool",
    "verified_at": "date",
    "review_after": "date",
}
ENUMS: Mapping[str, Sequence[str]] = {"type": TYPES, "status": STATUSES}
REQUIRED = ("type", "status")
REQUIRED_BY_TYPE: Mapping[str, Sequence[str]] = {
    "software": ("software", "version", "toolchain", "eb_major"),
    "issue": ("eb_major",),
    "recipe": ("eb_major",),
    "easyblock": ("eb_major",),
    "toolchain": ("eb_major",),
}
REQUIRED_WHEN_VERIFIED = ("evidence", "verified_at", "verified_by", "review_after")
NUMBER_LIKE = re.compile(r"-?\d+(?:\.\d+)?")
ALLOW_MARKER = "kb-lint: allow"
MAX_SIGNATURE_LENGTH = 200
MAX_SIGNATURE_WORDS = 20
PLACEHOLDER = re.compile(r"<[^>]*>|\$\{?\w+\}?|\*+|x{3,}|\.{3,}", re.IGNORECASE)
# An identifier is matched once from its start, so a long line stays cheap;
# whether the identifier names a secret is decided separately.
# The value sits in a lookahead, so an assignment inside a value
# ("config: password=...") is still examined; its length is bounded to keep
# lines such as "a=a=a=..." cheap.
ASSIGNMENT = re.compile(
    r"(?<![\w-])(?P<name>[\w-]+)[\"']?\s*[:=]"
    r"(?=\s*[\"']?(?P<value>[^\s\"']{8,200}))"
)
SECRET_NAME = re.compile(
    r"(?i)(?:^|[_-])(?:pass(?:word|wd)?|secret|token|api[_-]?key)(?:$|[_-])"
)
SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}\b"),
)
PRIVATE_IP = re.compile(
    r"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))"
    r"\.\d{1,3}\.\d{1,3}(?![\d.])"
)


@dataclass(frozen=True)
class Finding:
    """One problem found in a note."""

    path: str
    line: int
    level: str
    code: str
    message: str


def main(
    argv: Sequence[str],
    environ: Mapping[str, str],
    repo_root: Path = REPO_ROOT,
) -> int:
    """Run eb-kb-lint with ``argv`` and return its exit code."""
    args = _build_parser().parse_args(argv)
    try:
        config = load_config(repo_root, environ)
    except ConfigError as exc:
        print(f"eb-kb-lint: {exc}", file=sys.stderr)
        return EXIT_ERROR
    notes = load_notes(config.kb_dir, "kb", repo_root)
    notes += load_notes(config.inbox_dir, "inbox", repo_root)
    findings = lint(notes, config.inbox_dir, args.today or date.today())
    errors = sum(finding.level == ERROR for finding in findings)
    warnings = len(findings) - errors
    if args.json:
        data = {
            "errors": errors,
            "warnings": warnings,
            "findings": [dataclasses.asdict(finding) for finding in findings],
        }
        print(json.dumps(data))
    else:
        lines = [f"{f.path}:{f.line}: {f.level} {f.code} {f.message}" for f in findings]
        lines.append(f"{len(notes)} notes, {errors} errors, {warnings} warnings")
        print("\n".join(escape(line) for line in lines))
    failed = errors or (args.strict and warnings)
    return EXIT_FINDINGS if failed else 0


def lint(notes: Sequence[Note], inbox_dir: Path, today: date) -> list[Finding]:
    """Return every finding for ``notes``, ordered by path and line."""
    findings: list[Finding] = []
    for note in notes:
        if note.error:
            code = "symlink" if note.path.is_symlink() else "frontmatter"
            findings.append(Finding(note.relpath, 1, ERROR, code, note.error))
            continue
        findings += _check_schema(note)
        findings += _check_zone(note)
        findings += _check_links(note, inbox_dir)
        findings += _check_secrets(note)
        findings += _check_review(note, today)
        findings += _check_signature(note)
    findings += _check_duplicates(notes)
    findings += _check_orphans(notes)
    return sorted(findings, key=lambda f: (f.path, f.line, f.code))


def _error(note: Note, line: int, code: str, message: str) -> Finding:
    return Finding(note.relpath, line, ERROR, code, message)


def _check_schema(note: Note) -> Iterator[Finding]:
    for key, found in note.meta.items():
        kind = SCHEMA.get(key)
        if kind is None:
            yield _error(note, found.line, "unknown-key", f"unknown key '{key}'")
            continue
        yield from _check_value(note, key, kind, found)
    note_type = str(note.get("type") or "")
    for key in (*REQUIRED, *REQUIRED_BY_TYPE.get(note_type, ())):
        if not _present(note, key):
            yield _error(note, 1, "required", f"'{key}' is required")
    # A map of content only lists other notes; it has nothing to verify.
    if note.get("status") == "verified" and note_type != "moc":
        for key in REQUIRED_WHEN_VERIFIED:
            if not _present(note, key):
                message = f"a verified note needs '{key}'"
                yield _error(note, 1, "verified", message)


def _present(note: Note, key: str) -> bool:
    return note.get(key) not in (None, "", [])


def _check_value(note: Note, key: str, kind: str, found: Field) -> Iterator[Finding]:
    """Check one value against the kind the schema gives its key."""
    value, line = found.value, found.line
    if value == [] and kind not in ("list", "int_list"):
        return  # an empty value; 'required' reports it when it matters
    if kind in ("list", "int_list"):
        if not isinstance(value, list):
            yield _error(note, line, "type", f"'{key}' must be a list, e.g. [a, b]")
        elif kind == "int_list":
            for item in value:
                if item not in EB_MAJORS or isinstance(item, bool):
                    allowed = ", ".join(map(str, EB_MAJORS))
                    message = f"'{key}' has '{item}'; allowed: {allowed}"
                    yield _error(note, line, "enum", message)
        return
    if isinstance(value, list):
        yield _error(note, line, "type", f"'{key}' must be a single value")
    elif kind == "bool":
        if not isinstance(value, bool):
            yield _error(note, line, "type", f"'{key}' must be true or false")
    elif isinstance(value, bool):
        yield _error(note, line, "type", f"'{key}' must be text, not true/false")
    elif kind == "date":
        if not as_date(value):
            message = f"'{key}' must be a date like 2026-12-24"
            yield _error(note, line, "date", message)
    elif not found.quoted and NUMBER_LIKE.fullmatch(str(value)):
        message = f"'{key}' looks like a number; quote it: \"{value}\""
        yield _error(note, line, "quote", message)
    elif kind == "enum" and value not in ENUMS[key]:
        allowed = ", ".join(ENUMS[key])
        yield _error(note, line, "enum", f"'{key}' is '{value}'; allowed: {allowed}")


def as_date(value: object) -> date | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _check_zone(note: Note) -> Iterator[Finding]:
    """Drafts live in the inbox, everything else in the knowledge base."""
    found = note.meta.get("status")
    if found is None:
        return
    is_draft = found.value == "draft"
    if note.zone == "kb" and is_draft:
        message = "a draft belongs in inbox/, not in the knowledge base"
        yield _error(note, found.line, "zone", message)
    elif note.zone == "inbox" and not is_draft:
        message = f"a note in inbox/ must have status draft, not '{found.value}'"
        yield _error(note, found.line, "zone", message)


def _check_links(note: Note, inbox_dir: Path) -> Iterator[Finding]:
    for link in note.links:
        if not link.resolved.exists():
            message = f"broken link: {link.target}"
            yield _error(note, link.line, "link", message)
        elif note.zone == "kb" and inbox_dir in link.resolved.parents:
            message = (
                f"a note in the knowledge base links to a draft in inbox: {link.target}"
            )
            yield _error(note, link.line, "draft-link", message)


def _check_secrets(note: Note) -> Iterator[Finding]:
    """Scan the whole file; the message never repeats the suspicious text."""
    try:
        lines = note.path.read_text(encoding="utf-8").split("\n")
    except OSError:
        return
    for number, line in enumerate(lines, 1):
        if ALLOW_MARKER in line:
            continue
        is_secret = any(pattern.search(line) for pattern in SECRET_PATTERNS) or any(
            SECRET_NAME.search(match.group("name"))
            and not PLACEHOLDER.fullmatch(match.group("value"))
            for match in ASSIGNMENT.finditer(line)
        )
        if is_secret:
            message = "looks like a secret; remove it"
            yield _error(note, number, "secret", message)
        elif PRIVATE_IP.search(line):
            message = "private IP address; remove it"
            yield _error(note, number, "private-ip", message)


def _check_review(note: Note, today: date) -> Iterator[Finding]:
    found = note.meta.get("review_after")
    due = as_date(found.value) if found else None
    if found and due and due < today:
        message = f"review was due on {due.isoformat()}"
        yield Finding(note.relpath, found.line, WARNING, "expired", message)


def _check_signature(note: Note) -> Iterator[Finding]:
    """A signature is one error line, not a page: matching it must stay cheap."""
    found = note.meta.get("signature")
    text = str(found.value) if found else ""
    if len(text) > MAX_SIGNATURE_LENGTH or len(text.split()) > MAX_SIGNATURE_WORDS:
        message = (
            f"signature is longer than {MAX_SIGNATURE_LENGTH} characters "
            f"or {MAX_SIGNATURE_WORDS} words; it is never matched"
        )
        yield _error(note, found.line if found else 1, "signature", message)


def _check_duplicates(notes: Sequence[Note]) -> Iterator[Finding]:
    """Titles and aliases must be unique, ignoring case."""
    seen: dict[str, Note] = {}
    for note in notes:
        if note.error:
            continue
        for name in dict.fromkeys(
            n.lower() for n in (note.title, *note.items("aliases"))
        ):
            first = seen.setdefault(name, note)
            if first is not note:
                found = note.meta.get("aliases")
                message = f"name '{name}' is already used by {first.relpath}"
                line = found.line if found else 1
                yield _error(note, line, "duplicate", message)


def _check_orphans(notes: Sequence[Note]) -> Iterator[Finding]:
    """A verified note nobody links to is hard to find."""
    linked = {
        link.resolved for note in notes if note.zone == "kb" for link in note.links
    }
    for note in notes:
        is_entry = note.path.name == "index.md" or "mocs" in note.path.parts
        if note.zone != "kb" or note.error or is_entry or note.path in linked:
            continue
        message = "no other note links here; add it to index.md or a map"
        yield Finding(note.relpath, 1, WARNING, "orphan", message)


def _date_argument(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a date like 2026-12-24") from None


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eb-kb-lint",
        description="Check the notes of the knowledge base and of the inbox.",
    )
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument(
        "--strict", action="store_true", help="fail on warnings as well"
    )
    parser.add_argument(
        "--today",
        type=_date_argument,
        help="date used for review_after checks (default: today)",
    )
    return parser
