"""Tests for searching the knowledge base."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from ebkit.kbsearch import main
from helpers import ENV, write_note


@pytest.fixture
def vault(repo: Path) -> Path:
    """A small knowledge base with verified notes, an archived one and a draft."""
    write_note(
        repo,
        "kb/issues/checksum-after-bump.md",
        "type: issue\nstatus: verified\neb_major: [5]\ntoolchain: [foss-2025b]\n"
        "tags: [easybuild, software/gromacs]\nsoftware: GROMACS\n"
        'signature: "Checksum verification for"\nrelated:\n  - ../recipes/bump.md',
        "# Checksum fails after a version bump\n\nIntro line.\n"
        "The checksum of the tarball changed upstream.\n",
    )
    write_note(
        repo,
        "kb/recipes/bump.md",
        "type: recipe\nstatus: verified\neb_major: [4, 5]\ntags: [easybuild]",
        "# Bump a version\n\nRun eb --inject-checksums sha256 after the bump.\n"
        "See [the issue](../issues/checksum-after-bump.md) and [gone](missing.md).\n",
    )
    write_note(
        repo,
        "kb/issues/old-rpath.md",
        "type: issue\nstatus: archived\neb_major: [4]",
        "# Old RPATH checksum workaround\n",
    )
    write_note(
        repo,
        "inbox/checksum-draft.md",
        "type: issue\nstatus: draft\neb_major: [5]",
        "# Draft about a checksum\n\nSee [bump](../kb/recipes/bump.md).\n",
    )
    return repo


def run(argv: list[str], repo: Path, capsys: pytest.CaptureFixture[str]) -> list[dict]:
    code = main(["--json", *argv], ENV, repo)
    out = capsys.readouterr().out
    assert code in (0, 1)
    return json.loads(out)["results"]


def paths(results: list[dict]) -> list[str]:
    return [result["path"] for result in results]


def test_query_ranks_title_and_signature_first(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    results = run(["checksum"], vault, capsys)
    assert paths(results) == ["kb/issues/checksum-after-bump.md", "kb/recipes/bump.md"]
    assert results[0]["title"] == "Checksum fails after a version bump"
    assert results[0]["snippet"] == "The checksum of the tarball changed upstream."
    assert results[0]["line"] == 15
    assert results[0]["status"] == "verified"
    assert results[0]["zone"] == "kb"


def test_all_terms_must_match(vault: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert paths(run(["checksum inject"], vault, capsys)) == ["kb/recipes/bump.md"]
    assert run(["checksum nonsense"], vault, capsys) == []


def test_archived_notes_are_hidden_unless_asked(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert "kb/issues/old-rpath.md" not in paths(run(["rpath"], vault, capsys))
    assert paths(run(["rpath", "--status", "archived"], vault, capsys)) == [
        "kb/issues/old-rpath.md"
    ]


def test_drafts_only_with_include_inbox(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert "inbox/checksum-draft.md" not in paths(run(["checksum"], vault, capsys))
    results = run(["checksum", "--include-inbox"], vault, capsys)
    assert paths(results)[-1] == "inbox/checksum-draft.md"
    assert results[-1]["zone"] == "inbox"


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["--type", "recipe"], ["kb/recipes/bump.md"]),
        (["--eb-major", "4"], ["kb/recipes/bump.md"]),
        (["--toolchain", "FOSS-2025b"], ["kb/issues/checksum-after-bump.md"]),
        (["--tag", "software"], ["kb/issues/checksum-after-bump.md"]),
        (["--tag", "software/gromacs"], ["kb/issues/checksum-after-bump.md"]),
        (["--software", "gromacs"], ["kb/issues/checksum-after-bump.md"]),
        (["--tag", "soft"], []),
        (
            ["--type", "issue", "--eb-major", "5", "bump"],
            ["kb/issues/checksum-after-bump.md"],
        ),
    ],
)
def test_filters(
    vault: Path,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    expected: list[str],
) -> None:
    assert paths(run(argv, vault, capsys)) == expected


def test_regex(vault: Path, capsys: pytest.CaptureFixture[str]) -> None:
    results = run(["--regex", r"inject-\w+ sha\d+"], vault, capsys)
    assert paths(results) == ["kb/recipes/bump.md"]
    assert main(["--regex", "(", "--json"], ENV, vault) == 2
    assert capsys.readouterr().err.startswith("eb-kb-search: ")


def test_limit_and_text_output(vault: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["checksum", "--limit", "1", "--include-inbox"], ENV, vault) == 0
    out = capsys.readouterr().out
    assert out.count("kb/") == 1
    assert "[issue, verified, eb5, foss-2025b]" in out
    assert "2 more" in out
    assert main(["checksum", "--include-inbox"], ENV, vault) == 0
    assert "DRAFT" in capsys.readouterr().out


def test_no_results_exit_code(vault: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["nothing-like-this"], ENV, vault) == 1
    assert "no notes found" in capsys.readouterr().out


def test_links_of(vault: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--links-of", "kb/recipes/bump.md", "--json"], ENV, vault) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["note"] == "kb/recipes/bump.md"
    assert data["outgoing"] == [
        {"path": "kb/issues/checksum-after-bump.md", "exists": True},
        {"path": "kb/recipes/missing.md", "exists": False},
    ]
    assert data["backlinks"] == [
        "inbox/checksum-draft.md",
        "kb/issues/checksum-after-bump.md",
    ]
    assert main(["--links-of", "kb/nope.md"], ENV, vault) == 2


def test_output_escapes_control_characters(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_note(repo, "kb/x.md", "type: issue\nstatus: verified", "# T\n\nbad \x1b[2J\n")
    assert main(["bad"], ENV, repo) == 0
    assert "\x1b" not in capsys.readouterr().out


def test_symlinked_notes_are_not_searched(
    vault: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("---\ntype: issue\nstatus: verified\n---\n# Outside zebra\n")
    (vault / "kb" / "link.md").symlink_to(outside)
    assert run(["zebra"], vault, capsys) == []
