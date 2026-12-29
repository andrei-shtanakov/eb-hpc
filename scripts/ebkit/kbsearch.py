"""Search the knowledge base and return short, ranked results.

Verified notes in ``kb/`` are searched by default; drafts from ``inbox/`` only
on request. Archived and deprecated notes stay hidden unless a status is asked
for, so an outdated fix is not offered again.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ebkit.config import REPO_ROOT, ConfigError, KitConfig, load_config
from ebkit.notes import Note, load_notes
from ebkit.text import clip, escape

DEFAULT_LIMIT = 10
SNIPPET_LENGTH = 200
HIDDEN_STATUSES = frozenset({"archived", "deprecated"})
FILTER_KEYS = ("type", "software", "eb_major", "toolchain", "tag", "status")
HEADLINE_KEYS = ("aliases", "signature")
KEYWORD_KEYS = ("tags", "software", "toolchain", "easyblock", "moduleclass")
EXIT_NOT_FOUND = 1
EXIT_ERROR = 2

Matcher = Callable[[str], int]


@dataclass(frozen=True)
class Hit:
    """A note that matched, with the line that shows why."""

    note: Note
    score: int
    snippet: str | None = None
    line: int | None = None


def main(
    argv: Sequence[str],
    environ: Mapping[str, str],
    repo_root: Path = REPO_ROOT,
) -> int:
    """Run eb-kb-search with ``argv`` and return its exit code."""
    args = _build_parser().parse_args(argv)
    try:
        config = load_config(repo_root, environ)
        if args.links_of:
            return handle_links(config, args.links_of, args.json)
        matchers = _matchers(args.query, args.regex)
    except (ConfigError, re.error) as exc:
        print(f"eb-kb-search: {exc}", file=sys.stderr)
        return EXIT_ERROR
    notes = load_notes(config.kb_dir, "kb", repo_root)
    if args.include_inbox:
        notes += load_notes(config.inbox_dir, "inbox", repo_root)
    filters = {key: getattr(args, key) for key in FILTER_KEYS if getattr(args, key)}
    hits = search(notes, matchers, filters)
    shown = hits[: args.limit]
    if args.json:
        print(json.dumps({"total": len(hits), "results": [_as_dict(h) for h in shown]}))
    else:
        print(_render(shown, len(hits)))
    return 0 if hits else EXIT_NOT_FOUND


def search(
    notes: Sequence[Note], matchers: Sequence[Matcher], filters: Mapping[str, str]
) -> list[Hit]:
    """Return the notes that pass ``filters`` and match every matcher.

    The best hits come first: a match in the title, an alias or the error
    signature counts most, then tags, then the body. Verified notes always go
    before drafts, whatever the score.
    """
    hits = []
    for note in notes:
        if note.error or not _passes(note, filters):
            continue
        hit = _match(note, matchers)
        if hit:
            hits.append(hit)
    return sorted(hits, key=lambda h: (h.note.zone != "kb", -h.score, h.note.relpath))


def handle_links(config: KitConfig, target: str, as_json: bool) -> int:
    """Print the outgoing links and the backlinks of one note."""
    repo_root = config.repo_root
    notes = load_notes(config.kb_dir, "kb", repo_root)
    notes += load_notes(config.inbox_dir, "inbox", repo_root)
    wanted = {Path(os.path.normpath(base / target)) for base in (repo_root, Path.cwd())}
    note = next((n for n in notes if n.path in wanted), None)
    if note is None:
        raise ConfigError(f"note not found: {target}")
    outgoing = [
        {"path": _relative(link.resolved, repo_root), "exists": link.resolved.exists()}
        for link in note.links
    ]
    backlinks = sorted(
        other.relpath
        for other in notes
        if other is not note and any(link.resolved == note.path for link in other.links)
    )
    if as_json:
        data = {"note": note.relpath, "outgoing": outgoing, "backlinks": backlinks}
        print(json.dumps(data))
        return 0
    lines = [f"{note.relpath}: {note.title}", "outgoing:"]
    lines += [
        f"  {item['path']}" + ("" if item["exists"] else " (missing)")
        for item in outgoing
    ]
    lines += ["backlinks:", *(f"  {path}" for path in backlinks)]
    print("\n".join(escape(line) for line in lines))
    return 0


def _matchers(query: str | None, regex: bool) -> list[Matcher]:
    """Turn the query into functions that count matches in a text."""
    if not query:
        return []
    if regex:
        pattern = re.compile(query, re.IGNORECASE)
        return [lambda text: len(pattern.findall(text))]
    return [_counter(term.lower()) for term in query.split()]


def _counter(term: str) -> Matcher:
    return lambda text: text.lower().count(term)


def _passes(note: Note, filters: Mapping[str, str]) -> bool:
    status = str(note.get("status") or "")
    if "status" not in filters and status in HIDDEN_STATUSES:
        return False
    for key, wanted in filters.items():
        values = [
            value.lower() for value in note.items("tags" if key == "tag" else key)
        ]
        wanted = wanted.lower()
        if key == "tag":
            if not any(v == wanted or v.startswith(f"{wanted}/") for v in values):
                return False
        elif wanted not in values:
            return False
    return True


def _match(note: Note, matchers: Sequence[Matcher]) -> Hit | None:
    """Score ``note``; None when some matcher finds nothing."""
    if not matchers:
        return Hit(note, 0)
    headline = " \n".join([note.title, *_values(note, HEADLINE_KEYS)])
    keywords = " \n".join(_values(note, KEYWORD_KEYS))
    score = 0
    for matcher in matchers:
        in_headline, in_keywords = matcher(headline), matcher(keywords)
        in_body = matcher(note.body)
        if not (in_headline or in_keywords or in_body):
            return None
        score += 5 * bool(in_headline) + 3 * bool(in_keywords) + min(in_body, 5)
    snippet, line = _snippet(note, matchers)
    return Hit(note, score, snippet, line)


def _values(note: Note, keys: Sequence[str]) -> list[str]:
    return [value for key in keys for value in note.items(key)]


def _snippet(note: Note, matchers: Sequence[Matcher]) -> tuple[str | None, int | None]:
    """Return the first body line that matches, preferring text over headings."""
    fallback: tuple[str | None, int | None] = (None, None)
    for number, line in enumerate(note.body.split("\n"), note.body_line):
        if not any(matcher(line) for matcher in matchers):
            continue
        found = (clip(line.strip(), SNIPPET_LENGTH), number)
        if not line.lstrip().startswith("#"):
            return found
        fallback = fallback if fallback[0] else found
    return fallback


def _relative(path: Path, repo_root: Path) -> str:
    return Path(os.path.relpath(path, repo_root)).as_posix()


def _as_dict(hit: Hit) -> dict[str, object]:
    note = hit.note
    return {
        "path": note.relpath,
        "zone": note.zone,
        "title": note.title,
        "type": note.get("type"),
        "status": note.get("status"),
        "eb_major": note.get("eb_major"),
        "toolchain": note.get("toolchain"),
        "score": hit.score,
        "snippet": hit.snippet,
        "line": hit.line,
    }


def _render(hits: Sequence[Hit], total: int) -> str:
    """Render hits as compact text: path with key facts, title, matching line."""
    if not hits:
        return "no notes found"
    lines = []
    for hit in hits:
        lines += headline(hit.note)
        if hit.snippet:
            lines.append(f"  L{hit.line}: {hit.snippet}")
    if total > len(hits):
        lines.append(
            f"... {total - len(hits)} more (raise --limit or narrow the query)"
        )
    return "\n".join(escape(line) for line in lines)


def headline(note: Note) -> list[str]:
    """Return the two lines that name a note: path with key facts, and title."""
    facts = [str(note.get("type") or "?"), str(note.get("status") or "?")]
    facts += [f"eb{major}" for major in note.items("eb_major")]
    facts += note.items("toolchain")
    draft = " DRAFT (unverified)" if note.zone != "kb" else ""
    return [f"{note.relpath} [{', '.join(facts)}]{draft}", f"  {note.title}"]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eb-kb-search",
        description="Search the knowledge base; prints short ranked results.",
    )
    parser.add_argument("query", nargs="?", help="words that must all occur")
    parser.add_argument("--regex", action="store_true", help="treat QUERY as a regex")
    parser.add_argument("--type", help="note type: issue, recipe, software, ...")
    parser.add_argument("--software", help="software name")
    parser.add_argument("--eb-major", dest="eb_major", help="EasyBuild major: 4 or 5")
    parser.add_argument("--toolchain", help="toolchain, e.g. foss-2025b")
    parser.add_argument("--tag", help="tag or tag prefix, e.g. software/gromacs")
    parser.add_argument(
        "--status", help="note status; also shows archived and deprecated notes"
    )
    parser.add_argument(
        "--include-inbox", action="store_true", help="also search unverified drafts"
    )
    parser.add_argument("--links-of", metavar="NOTE", help="show links of one note")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="default: 10")
    parser.add_argument("--json", action="store_true", help="print JSON")
    return parser
