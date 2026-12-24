"""Create a draft note in the inbox from a template of the knowledge base.

Drafts are the only notes an agent session writes; they reach the knowledge
base through review. An existing file is never overwritten.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from ebkit.config import REPO_ROOT, ConfigError, KitConfig, load_config
from ebkit.notes import HEADING, NoteError, load_notes, parse_frontmatter
from ebkit.text import UNSAFE_CHARACTER, escape

EXIT_EXISTS = 1
EXIT_ERROR = 2
EB_MAJORS = ("4", "5")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]*")
MIN_SLUG_LENGTH = 3
MAX_SLUG_LENGTH = 60
BARE_ITEM = re.compile(r"[A-Za-z][\w./+-]*")
TEXT_OPTIONS = ("software", "version", "eb_version", "signature")


class NewNoteError(Exception):
    """A request that cannot produce a valid draft."""


def main(
    argv: Sequence[str],
    environ: Mapping[str, str],
    repo_root: Path = REPO_ROOT,
) -> int:
    """Run eb-kb-new with ``argv`` and return its exit code."""
    args = _build_parser().parse_args(argv)
    try:
        config = load_config(repo_root, environ)
        text = render(_template(config, args.type), args.title, _fields(args))
        path = config.inbox_dir / f"{_slug(args.slug, args.title)}.md"
    except (ConfigError, NewNoteError, NoteError) as exc:
        print(escape(f"eb-kb-new: {exc}"), file=sys.stderr)
        return EXIT_ERROR
    known = [] if args.force else _same_signature(config, args.signature)
    if known:
        message = f"a note with this signature already exists: {', '.join(known)}"
        print(
            escape(f"eb-kb-new: {message}; update it or pass --force"), file=sys.stderr
        )
        return EXIT_EXISTS
    relpath = _relative(path, repo_root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "x", encoding="utf-8") as handle:
            handle.write(text)
    except FileExistsError:
        print(f"eb-kb-new: {relpath} already exists", file=sys.stderr)
        return EXIT_EXISTS
    print(json.dumps({"path": relpath}) if args.json else relpath)
    return 0


def render(template: str, title: str, fields: Mapping[str, object]) -> str:
    """Return ``template`` with the given frontmatter fields and heading set.

    Only fields the template already has can be set; ``tags`` are added to the
    template's own.
    """
    title = _clean("title", title)
    meta, _, body_line = parse_frontmatter(template)
    lines = template.split("\n")
    for key, value in fields.items():
        if key not in meta:
            raise NewNoteError(f"the template has no field '{key}'")
        if key == "tags" and isinstance(meta[key].value, list):
            value = [*meta[key].value, *value]  # type: ignore[misc]
        lines[meta[key].line - 1] = f"{key}: {_format(key, value)}"
    for index in range(body_line - 1, len(lines)):
        if HEADING.match(lines[index]):
            lines[index] = f"# {title}"
            return "\n".join(lines)
    raise NewNoteError("the template has no '# heading'")


def _template(config: KitConfig, note_type: str) -> str:
    path = config.kb_dir / "templates" / f"{note_type}.md"
    if not re.fullmatch(r"[a-z]+", note_type) or not path.is_file():
        raise NewNoteError(f"no template for type '{note_type}' in kb/templates")
    return path.read_text(encoding="utf-8")


def _fields(args: argparse.Namespace) -> dict[str, object]:
    """Collect the frontmatter fields given on the command line."""
    fields: dict[str, object] = {
        key: getattr(args, key)
        for key in TEXT_OPTIONS
        if getattr(args, key) is not None
    }
    if args.toolchain:
        fields["toolchain"] = args.toolchain
    if args.tag:
        fields["tags"] = args.tag
    if args.eb_major:
        if not set(args.eb_major) <= set(EB_MAJORS):
            raise NewNoteError(f"--eb-major must be one of: {', '.join(EB_MAJORS)}")
        fields["eb_major"] = [int(major) for major in args.eb_major]
    return fields


def _format(key: str, value: object) -> str:
    if not isinstance(value, list):
        return _quote(key, str(value))
    items = [
        str(item)
        if isinstance(item, int) or BARE_ITEM.fullmatch(str(item))
        else _quote(key, str(item))
        for item in value
    ]
    return f"[{', '.join(items)}]"


def _quote(key: str, value: str) -> str:
    """Quote a value; the note format has no escapes inside quotes."""
    value = _clean(key, value)
    for quote in "\"'":
        if quote not in value:
            return f"{quote}{value}{quote}"
    raise NewNoteError(f"'{key}' cannot hold both kinds of quotes")


def _clean(name: str, value: str) -> str:
    value = value.strip()
    if not value or UNSAFE_CHARACTER.search(value) or "\n" in value:
        raise NewNoteError(f"'{name}' must be one line of plain text")
    return value


def _slug(given: str | None, title: str) -> str:
    slug = given or re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    slug = slug if given else slug[:MAX_SLUG_LENGTH].strip("-")
    if len(slug) < MIN_SLUG_LENGTH or not SLUG.fullmatch(slug):
        raise NewNoteError(
            "pass --slug with a file name of lowercase Latin letters, digits and '-'"
        )
    return slug


def _same_signature(config: KitConfig, signature: str | None) -> list[str]:
    """Return notes that already record this error signature."""
    if not signature:
        return []
    wanted = _normal(signature)
    notes = load_notes(config.kb_dir, "kb", config.repo_root)
    notes += load_notes(config.inbox_dir, "inbox", config.repo_root)
    return [
        note.relpath
        for note in notes
        if not note.error and _normal(str(note.get("signature") or "")) == wanted
    ]


def _normal(text: str) -> str:
    return " ".join(text.lower().split())


def _relative(path: Path, repo_root: Path) -> str:
    try:
        return path.relative_to(repo_root).as_posix()
    except ValueError:
        return str(path)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eb-kb-new",
        description="Create a draft note in the inbox from a template.",
    )
    parser.add_argument("type", help="template name: issue, recipe, software")
    parser.add_argument("title", help="heading of the note")
    parser.add_argument("--slug", help="file name without .md (default: from title)")
    parser.add_argument("--software", help="software name")
    parser.add_argument("--version", help="software version")
    parser.add_argument("--toolchain", action="append", help="repeatable")
    parser.add_argument("--eb-major", dest="eb_major", action="append", help="4 or 5")
    parser.add_argument("--eb-version", dest="eb_version", help="e.g. 5.4.0")
    parser.add_argument("--signature", help="error text without paths and versions")
    parser.add_argument("--tag", action="append", help="extra tag; repeatable")
    parser.add_argument(
        "--force", action="store_true", help="create even if the signature is known"
    )
    parser.add_argument("--json", action="store_true", help="print JSON")
    return parser
