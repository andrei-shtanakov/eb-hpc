"""Tests for creating a draft note in the inbox."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from ebkit import kblint
from ebkit.config import REPO_ROOT
from ebkit.kbnew import main
from ebkit.notes import parse_frontmatter
from helpers import ENV, write_note

TITLE = "Checksum fails after a version bump"
SLUG = "checksum-fails-after-a-version-bump"


@pytest.fixture
def kit(repo: Path) -> Path:
    """A test repository with the real note templates."""
    shutil.copytree(REPO_ROOT / "kb" / "templates", repo / "kb" / "templates")
    return repo


def test_creates_a_draft_from_the_template(
    kit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [
        "issue",
        TITLE,
        "--software",
        "GROMACS",
        "--toolchain",
        "foss-2025b",
        "--eb-version",
        "5.4.0",
        "--signature",
        "Checksum verification for X failed",
        "--tag",
        "software/gromacs",
    ]
    assert main(argv, ENV, kit) == 0
    assert capsys.readouterr().out.strip() == f"inbox/{SLUG}.md"
    meta, body, _ = parse_frontmatter((kit / "inbox" / f"{SLUG}.md").read_text())
    values = {key: found.value for key, found in meta.items()}
    assert values["type"] == "issue"
    assert values["status"] == "draft"
    assert values["software"] == "GROMACS"
    assert values["toolchain"] == ["foss-2025b"]
    assert values["eb_version"] == "5.4.0"
    assert values["signature"] == "Checksum verification for X failed"
    assert values["tags"] == ["easybuild", "software/gromacs"]
    assert meta["eb_version"].quoted
    assert body.lstrip().startswith(f"# {TITLE}\n")
    assert "## Симптом" in body


def test_new_draft_passes_the_linter(
    kit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["issue", TITLE, "--software", "12"], ENV, kit) == 0
    capsys.readouterr()
    assert kblint.main(["--json", "--today", "2026-12-24"], ENV, kit) == 0
    assert json.loads(capsys.readouterr().out)["findings"] == []


def test_json_output_and_explicit_slug(
    kit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        main(["recipe", "Обновление версии", "--slug", "bump", "--json"], ENV, kit) == 0
    )
    assert json.loads(capsys.readouterr().out) == {"path": "inbox/bump.md"}
    assert "# Обновление версии\n" in (kit / "inbox" / "bump.md").read_text()


def test_never_overwrites_a_note(kit: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["issue", TITLE], ENV, kit) == 0
    path = kit / "inbox" / f"{SLUG}.md"
    path.write_text("mine")
    assert main(["issue", TITLE], ENV, kit) == 1
    assert "already exists" in capsys.readouterr().err
    assert path.read_text() == "mine"


def test_dangling_symlink_is_not_written_through(
    kit: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (kit / "inbox").mkdir()
    target = tmp_path / "elsewhere.md"
    (kit / "inbox" / f"{SLUG}.md").symlink_to(target)
    assert main(["issue", TITLE], ENV, kit) == 1
    assert not target.exists()


def test_known_signature_is_reported_instead_of_a_new_note(
    kit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_note(
        kit,
        "kb/issues/known.md",
        'type: issue\nstatus: verified\nsignature: "Checksum  verification failed"',
        "# Known\n",
    )
    argv = ["issue", TITLE, "--signature", "checksum verification FAILED"]
    assert main(argv, ENV, kit) == 1
    assert "kb/issues/known.md" in capsys.readouterr().err
    assert not (kit / "inbox" / f"{SLUG}.md").exists()
    assert main([*argv, "--force"], ENV, kit) == 0


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["nonsense", TITLE], "no template"),
        (["../../etc/passwd", TITLE], "no template"),
        (["issue", "  "], "title"),
        (["issue", "Line\nbreak"], "title"),
        (["issue", "Заголовок"], "--slug"),
        (["issue", TITLE, "--slug", "../up"], "--slug"),
        (["issue", TITLE, "--version", "1.0"], "no field 'version'"),
        (["issue", TITLE, "--software", "a\nstatus: verified"], "software"),
        (["issue", TITLE, "--software", "both \" and '"], "software"),
        (["issue", TITLE, "--eb-major", "6"], "eb-major"),
    ],
)
def test_bad_arguments(
    kit: Path, capsys: pytest.CaptureFixture[str], argv: list[str], message: str
) -> None:
    assert main(argv, ENV, kit) == 2
    assert message in capsys.readouterr().err
    assert not (kit / "inbox").exists() or not list((kit / "inbox").iterdir())


def test_values_that_need_quotes_survive(
    kit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [
        "software",
        "GROMACS 2025.3",
        "--software",
        "GROMACS",
        "--version",
        "2025.3",
        "--toolchain",
        "foss-2025b",
        "--toolchain",
        "odd, name # x",
        "--signature",
        'say "hi" # not a comment',
        "--eb-major",
        "4",
        "--eb-major",
        "5",
    ]
    assert main(argv, ENV, kit) == 2  # the software template has no signature
    assert (
        main([a for a in argv if "say" not in a and a != "--signature"], ENV, kit) == 0
    )
    meta, _, _ = parse_frontmatter((kit / "inbox" / "gromacs-2025-3.md").read_text())
    assert meta["version"].value == "2025.3" and meta["version"].quoted
    assert meta["toolchain"].value == ["foss-2025b", "odd, name # x"]
    assert meta["eb_major"].value == [4, 5]
    capsys.readouterr()
    assert (
        main(["issue", "Q", "--slug", "quo", "--signature", 'say "hi" # x'], ENV, kit)
        == 0
    )
    meta, _, _ = parse_frontmatter((kit / "inbox" / "quo.md").read_text())
    assert meta["signature"].value == 'say "hi" # x'
