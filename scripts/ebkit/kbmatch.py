"""Find the notes of the knowledge base whose error signature is in a log.

A note records the text of its error in the ``signature`` field, without the
parts that change from one build to the next: paths, versions, hashes. This
tool digests a build log and lists the notes whose signature occurs in it:
first those found in the error itself, then those found elsewhere in the log.
The words of a signature must come in the same order, with at most a few
other words between two of them. It compares texts; whether a note really
applies is for the reader to decide.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ebkit.config import REPO_ROOT, ConfigError, load_config
from ebkit.kblint import MAX_SIGNATURE_LENGTH, MAX_SIGNATURE_WORDS, as_date
from ebkit.kbsearch import HIDDEN_STATUSES, headline
from ebkit.logdigest import Digest, parse_log, read_source
from ebkit.notes import Note, load_notes
from ebkit.text import clip, escape, squash

MIN_SIGNATURE = 8
MAX_GAP = 4
DEFAULT_LIMIT = 10
EXIT_NOT_FOUND = 1
EXIT_ERROR = 2
IN_ERROR = "error"
IN_LOG = "log"
PLACES = {IN_ERROR: "in the error", IN_LOG: "elsewhere in the log"}


@dataclass(frozen=True)
class Match:
    """A note whose signature occurs in the log."""

    note: Note
    signature: str
    found_in: str
    cautions: tuple[str, ...] = ()


def main(
    argv: Sequence[str],
    environ: Mapping[str, str],
    repo_root: Path = REPO_ROOT,
) -> int:
    """Run eb-kb-match with ``argv`` and return its exit code."""
    args = _build_parser().parse_args(argv)
    try:
        config = load_config(repo_root, environ)
        source, text = read_source(args.log, environ, repo_root)
    except (ConfigError, OSError) as exc:
        print(f"eb-kb-match: {exc}", file=sys.stderr)
        return EXIT_ERROR
    notes = load_notes(config.kb_dir, "kb", repo_root)
    if args.include_inbox:
        notes += load_notes(config.inbox_dir, "inbox", repo_root)
    digest = parse_log(text)
    matches = match_notes(notes, digest, text, date.today())
    shown = matches[: args.limit]
    if args.json:
        data = {
            "log": source,
            "status": digest.status,
            "error": digest.error,
            "total": len(matches),
            "matches": [_as_dict(match) for match in shown],
        }
        print(json.dumps(data))
    else:
        print(_render(source, digest, shown, len(matches)))
    return 0 if matches else EXIT_NOT_FOUND


def match_notes(
    notes: Sequence[Note], digest: Digest, text: str, today: date
) -> list[Match]:
    """Return the notes whose signature occurs in the log, best first.

    A log of a successful build matches nothing. Notes from ``kb/`` go before
    drafts, a signature found in the error before one found elsewhere, a note
    without cautions before one with them, a longer signature before a
    shorter one.
    """
    if digest.status == "success":
        return []
    error = squash("\n".join(_error_lines(digest)))
    whole = squash(text)
    matches = []
    for note in notes:
        signature = squash(str(note.get("signature") or ""))
        if note.error or str(note.get("status")) in HIDDEN_STATUSES:
            continue
        words = signature.split()
        if not MIN_SIGNATURE <= len(signature) <= MAX_SIGNATURE_LENGTH:
            continue
        if len(words) > MAX_SIGNATURE_WORDS or not occurs(words, whole):
            continue
        found_in = IN_ERROR if occurs(words, error) else IN_LOG
        cautions = tuple(_cautions(note, digest, today))
        matches.append(Match(note, signature, found_in, cautions))
    return sorted(
        matches,
        key=lambda m: (
            m.note.zone != "kb",
            m.found_in != IN_ERROR,
            len(m.cautions),
            -len(m.signature),
            m.note.relpath,
        ),
    )


def occurs(words: Sequence[str], text: str) -> bool:
    """Tell whether ``words`` occur in ``text`` in order, with short gaps.

    Both are lower case with single spaces. A word of the signature may be a
    part of a longer word of the text, so quotes and punctuation around it do
    not matter. Up to ``MAX_GAP`` other words may stand between two words of
    the signature: the path or the hash that the signature leaves out.

    The time is linear in the length of the text: for each word of the
    signature only the places where the words before it fit are kept.
    """
    if not words or any(word not in text for word in words):
        return False
    tokens = text.split(" ")
    places = {i for i, token in enumerate(tokens) if words[0] in token}
    for word in words[1:]:
        reach = {i + step for i in places for step in range(1, MAX_GAP + 2)}
        places = {i for i in reach if i < len(tokens) and word in tokens[i]}
        if not places:
            return False
    return True


def _error_lines(digest: Digest) -> list[str]:
    """The text that describes the failure: the error and the command output."""
    lines = [digest.error or ""]
    if digest.command:
        lines += digest.command.excerpt
    return lines


def _cautions(note: Note, digest: Digest, today: date) -> list[str]:
    """Reasons why a matching note may not apply to this log."""
    cautions = []
    software = str(note.get("software") or "")
    if software and digest.name and software.lower() != digest.name.lower():
        cautions.append(f"written for {software}; this log is of {digest.name}")
    majors = note.items("eb_major")
    major = (digest.eb_version or "").split(".")[0]
    if majors and major and major not in majors:
        cautions.append(
            f"written for EasyBuild {', '.join(majors)}; this log is of {major}"
        )
    due = as_date(note.get("review_after"))
    if due and due < today:
        cautions.append(f"review was due on {due.isoformat()}")
    return cautions


def _as_dict(match: Match) -> dict[str, object]:
    note = match.note
    return {
        "path": note.relpath,
        "zone": note.zone,
        "title": note.title,
        "status": note.get("status"),
        "signature": match.signature,
        "found_in": match.found_in,
        "cautions": list(match.cautions),
    }


def _render(source: str, digest: Digest, matches: Sequence[Match], total: int) -> str:
    lines = [f"log: {source}"]
    if digest.error:
        lines.append(f"error: {digest.error}")
    if digest.status == "success":
        lines.append("no error found in the log: the build succeeded")
    elif not matches:
        lines.append("no note has a signature that occurs in this log")
    for match in matches:
        lines += headline(match.note)
        place = PLACES[match.found_in]
        lines.append(f'  signature found {place}: "{match.signature}"')
        lines += [f"  caution: {caution}" for caution in match.cautions]
    if total > len(matches):
        lines.append(f"... {total - len(matches)} more (raise --limit)")
    return "\n".join(clip(escape(line)) for line in lines)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eb-kb-match",
        description=(
            "List the notes whose error signature occurs in a build log. "
            "Exit code 1 means no note matched."
        ),
    )
    parser.add_argument(
        "log",
        nargs="?",
        help="log file, or - for standard input (default: the newest log)",
    )
    parser.add_argument(
        "--include-inbox", action="store_true", help="also match unverified drafts"
    )
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="default: 10")
    parser.add_argument("--json", action="store_true", help="print JSON")
    return parser
