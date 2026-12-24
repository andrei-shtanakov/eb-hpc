"""Tests for reading knowledge-base notes."""

from __future__ import annotations

from pathlib import Path

import pytest
from ebkit.notes import NoteError, load_notes, parse_frontmatter

NOTE = """---
type: issue
software: GROMACS
version: "2025.3"
toolchain: [foss-2025b, "intel-2025a"]
eb_major: [5]
gpu: false
status: verified   # trailing comment
tags:
  - easybuild
  - software/gromacs
evidence: "PR #42: log digest"
aliases: []
---
# Checksum fails after bump

Body [link](../recipes/bump.md#steps) and [site](https://example.org/a.md).
"""


def test_parse_frontmatter_values() -> None:
    meta, body, body_line = parse_frontmatter(NOTE)
    values = {key: field.value for key, field in meta.items()}
    assert values == {
        "type": "issue",
        "software": "GROMACS",
        "version": "2025.3",
        "toolchain": ["foss-2025b", "intel-2025a"],
        "eb_major": [5],
        "gpu": False,
        "status": "verified",
        "tags": ["easybuild", "software/gromacs"],
        "evidence": "PR #42: log digest",
        "aliases": [],
    }
    assert meta["version"].quoted and not meta["software"].quoted
    assert meta["tags"].line == 9
    assert body.startswith("# Checksum fails")
    assert body_line == 15


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("# no frontmatter\n", "frontmatter"),
        ("---\ntype: issue\n", "not closed"),
        ("---\ntype: issue\ntype: recipe\n---\n", "duplicate"),
        ("---\nnested:\n  key: value\n---\n", "line 3"),
        ("---\ntext: |\n  block\n---\n", "line 2"),
        ("---\njust a line\n---\n", "line 2"),
        ("---\nlist: [a, b\n---\n", "line 2"),
    ],
)
def test_parse_frontmatter_errors(text: str, fragment: str) -> None:
    with pytest.raises(NoteError, match=fragment):
        parse_frontmatter(text)


def test_load_notes_title_links_and_exclusions(tmp_path: Path) -> None:
    kb = tmp_path / "kb"
    (kb / "issues").mkdir(parents=True)
    (kb / "templates").mkdir()
    (kb / ".obsidian").mkdir()
    (kb / "issues" / "checksum.md").write_text(NOTE)
    (kb / "templates" / "issue.md").write_text("---\ntype: issue\n---\n")
    (kb / ".obsidian" / "x.md").write_text("ignored")
    (kb / "broken.md").write_text("no frontmatter here\n")
    notes = load_notes(kb, "kb", tmp_path)
    by_name = {note.relpath: note for note in notes}
    assert set(by_name) == {"kb/issues/checksum.md", "kb/broken.md"}
    note = by_name["kb/issues/checksum.md"]
    assert note.title == "Checksum fails after bump"
    assert note.zone == "kb"
    assert note.error is None
    assert [(link.target, link.line) for link in note.links] == [
        ("../recipes/bump.md", 17)
    ]
    assert note.links[0].resolved == kb / "recipes" / "bump.md"
    assert by_name["kb/broken.md"].error is not None
    assert by_name["kb/broken.md"].title == "broken"


def test_links_from_frontmatter_and_code_blocks(tmp_path: Path) -> None:
    kb = tmp_path / "kb"
    kb.mkdir()
    (kb / "a.md").write_text(
        '---\ntype: issue\nrelated:\n  - b.md\nsuperseded_by: "c.md"\n'
        "source_url: https://x.org/y.md\n---\n"
        "```\n[not a link](d.md)\n```\n[space](my%20note.md) [anchor](#top)\n"
    )
    (note,) = load_notes(kb, "kb", tmp_path)
    assert [link.target for link in note.links] == ["b.md", "c.md", "my%20note.md"]
    assert note.links[2].resolved == kb / "my note.md"
