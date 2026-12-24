"""Read knowledge-base notes: Markdown files with flat YAML frontmatter.

Only the small part of YAML that the note schema needs is understood: one
``key: value`` per line, quoted or bare scalars, inline lists and block lists.
Anything else is reported as an error, so a note never means one thing here
and another thing in Obsidian.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Union
from urllib.parse import unquote

Scalar = Union[str, int, bool]
Value = Union[Scalar, list[Scalar]]

DELIMITER = "---"
SKIPPED_DIRS = frozenset({"templates", ".obsidian", ".index", ".git"})
LINK_KEYS = ("dependencies", "related", "supersedes", "superseded_by")
KEY_LINE = re.compile(r"^(?P<key>[A-Za-z_][\w-]*):(?:\s+(?P<value>.*))?$")
ITEM_LINE = re.compile(r"^\s+-\s+(?P<value>.*)$")
MARKDOWN_LINK = re.compile(r"\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
HEADING = re.compile(r"^#\s+(?P<title>.+?)\s*#*$")
EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|#|//)", re.IGNORECASE)


class NoteError(Exception):
    """A note cannot be read."""


@dataclass(frozen=True)
class Field:
    """One frontmatter value with its position in the file."""

    value: Value
    line: int
    quoted: bool = False


@dataclass(frozen=True)
class Link:
    """A relative link from a note to another file."""

    target: str
    line: int
    resolved: Path


@dataclass(frozen=True)
class Note:
    """A note of the knowledge base or of the inbox."""

    path: Path
    relpath: str
    zone: str
    title: str
    meta: dict[str, Field] = field(default_factory=dict)
    body: str = ""
    body_line: int = 1
    links: tuple[Link, ...] = ()
    error: str | None = None

    def get(self, key: str) -> Value | None:
        """Return the value of a frontmatter key, or None."""
        found = self.meta.get(key)
        return None if found is None else found.value

    def items(self, key: str) -> list[str]:
        """Return a frontmatter value as a list of strings."""
        value = self.get(key)
        if value is None or value == "":
            return []
        return [str(item) for item in (value if isinstance(value, list) else [value])]


def load_notes(root: Path, zone: str, repo_root: Path) -> list[Note]:
    """Read every note below ``root``; unreadable ones carry ``error``.

    Templates and tool directories are skipped. ``relpath`` is relative to
    ``repo_root`` and uses forward slashes.
    """
    notes = []
    for path in sorted(_markdown_files(root)):
        relpath = Path(os.path.relpath(path, repo_root)).as_posix()
        if path.is_symlink():
            # Never read through a link: it may point outside the knowledge base.
            error = "symbolic links are not allowed among notes"
            notes.append(Note(path, relpath, zone, path.stem, error=error))
            continue
        try:
            text = path.read_text(encoding="utf-8")
            meta, body, body_line = parse_frontmatter(text)
        except (NoteError, OSError, UnicodeDecodeError) as exc:
            notes.append(Note(path, relpath, zone, path.stem, error=str(exc)))
            continue
        links = (*_meta_links(path, meta), *_body_links(path, body, body_line))
        title = _title(body) or path.stem
        notes.append(Note(path, relpath, zone, title, meta, body, body_line, links))
    return notes


def parse_frontmatter(text: str) -> tuple[dict[str, Field], str, int]:
    """Split a note into frontmatter fields, body and the body's first line.

    Raises ``NoteError`` that names the line when the frontmatter is missing,
    not closed, or uses YAML outside the supported subset.
    """
    lines = text.split("\n")
    if lines[0].strip() != DELIMITER:
        raise NoteError("frontmatter is missing: the first line must be '---'")
    try:
        end = next(i for i, line in enumerate(lines[1:], 1) if line.strip() == "---")
    except StopIteration:
        raise NoteError("frontmatter is not closed with '---'") from None
    meta: dict[str, Field] = {}
    key: str | None = None
    for number, raw in enumerate(lines[1:end], 2):
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        item = ITEM_LINE.match(line)
        if item and key is not None and isinstance(meta[key].value, list):
            scalar, _ = _scalar(item.group("value"), number)
            meta[key].value.append(scalar)  # type: ignore[union-attr]
            continue
        match = KEY_LINE.match(line)
        if not match:
            raise NoteError(f"line {number}: expected 'key: value' or '  - item'")
        key = match.group("key")
        if key in meta:
            raise NoteError(f"line {number}: duplicate key '{key}'")
        meta[key] = _field(match.group("value"), number)
    return meta, "\n".join(lines[end + 1 :]), end + 2


def _field(raw: str | None, number: int) -> Field:
    """Parse the value part of a ``key: value`` line."""
    text = _strip_comment(raw or "")
    if not text:
        return Field([], number)  # block list follows, or the key is empty
    if text[0] in "|>{&*!" or text == "-":
        raise NoteError(f"line {number}: unsupported YAML syntax '{text[0]}'")
    if text.startswith("["):
        if not text.endswith("]"):
            raise NoteError(f"line {number}: inline list is not closed with ']'")
        items = [_scalar(item, number)[0] for item in _split_list(text[1:-1])]
        return Field(items, number)
    value, quoted = _scalar(text, number)
    return Field(value, number, quoted)


def _scalar(raw: str, number: int) -> tuple[Scalar, bool]:
    """Parse a scalar; return it and whether it was quoted."""
    text = _strip_comment(raw)
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1], True
    if text[:1] in "\"'":
        raise NoteError(f"line {number}: quote is not closed")
    if text in ("true", "false"):
        return text == "true", False
    if re.fullmatch(r"-?\d+", text):
        return int(text), False
    return text, False


def _strip_comment(text: str) -> str:
    """Drop a trailing ``# comment`` that is outside quotes."""
    quote = ""
    for index, char in enumerate(text):
        if quote:
            quote = "" if char == quote else quote
        elif char in "\"'":
            quote = char
        elif char == "#" and (index == 0 or text[index - 1].isspace()):
            return text[:index].strip()
    return text.strip()


def _split_list(text: str) -> list[str]:
    """Split the inside of an inline list at commas outside quotes."""
    items, current, quote = [], "", ""
    for char in text:
        if quote:
            quote = "" if char == quote else quote
        elif char in "\"'":
            quote = char
        elif char == ",":
            items.append(current)
            current = ""
            continue
        current += char
    items.append(current)
    return [item.strip() for item in items if item.strip()]


def _markdown_files(root: Path) -> Iterator[Path]:
    if not root.is_dir():
        return
    for directory, subdirs, files in os.walk(root):
        subdirs[:] = [name for name in subdirs if name not in SKIPPED_DIRS]
        for name in files:
            if name.endswith(".md"):
                yield Path(directory) / name


def _title(body: str) -> str | None:
    """Return the first top-level heading of the body."""
    for line in body.split("\n"):
        match = HEADING.match(line)
        if match:
            return match.group("title")
    return None


def _link(path: Path, target: str, line: int) -> Link | None:
    """Build a link unless the target is external or an in-page anchor."""
    if EXTERNAL.match(target):
        return None
    file_part = unquote(target.split("#", 1)[0].split("?", 1)[0])
    if not file_part:
        return None
    resolved = Path(os.path.normpath(path.parent / file_part))
    return Link(target.split("#", 1)[0], line, resolved)


def _meta_links(path: Path, meta: dict[str, Field]) -> Iterator[Link]:
    for key in LINK_KEYS:
        found = meta.get(key)
        if found is None:
            continue
        values = found.value if isinstance(found.value, list) else [found.value]
        for value in values:
            if isinstance(value, str) and value.endswith(".md"):
                link = _link(path, value, found.line)
                if link:
                    yield link


def _body_links(path: Path, body: str, body_line: int) -> Iterator[Link]:
    """Yield Markdown links of the body, skipping fenced code blocks."""
    in_code = False
    for number, line in enumerate(body.split("\n"), body_line):
        if line.lstrip().startswith(("```", "~~~")):
            in_code = not in_code
            continue
        if in_code:
            continue
        for match in MARKDOWN_LINK.finditer(line):
            link = _link(path, match.group(1), number)
            if link:
                yield link
