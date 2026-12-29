"""Checks of the Copilot CLI skills shipped with the kit."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from ebkit.config import REPO_ROOT
from ebkit.notes import parse_frontmatter

SKILLS = sorted((REPO_ROOT / ".github" / "skills").glob("*/SKILL.md"))
KIT_COMMAND = re.compile(r"`(eb-[a-z-]+)\b")
SKILL_NAMES = {path.parent.name for path in SKILLS}


def test_skills_exist() -> None:
    assert SKILL_NAMES == {
        "eb-bump",
        "eb-diagnose",
        "eb-kb-capture",
        "eb-review",
        "eb-scaffold",
        "eb-test-module",
    }


@pytest.mark.parametrize("path", SKILLS, ids=lambda path: path.parent.name)
def test_skill_is_well_formed(path: Path) -> None:
    text = path.read_text()
    meta, body, _ = parse_frontmatter(text)
    assert set(meta) == {"name", "description"}
    assert meta["name"].value == path.parent.name
    assert re.fullmatch(r"[a-z][a-z0-9-]*", path.parent.name)
    description = meta["description"].value
    assert isinstance(description, str) and 40 <= len(description) <= 1024
    # A plain YAML scalar must not contain ": " or " #".
    assert ": " not in description and " #" not in description
    assert len(text.split("\n")) <= 500
    assert body.strip()


@pytest.mark.parametrize("path", SKILLS, ids=lambda path: path.parent.name)
def test_skill_names_only_existing_commands(path: Path) -> None:
    commands = set(KIT_COMMAND.findall(path.read_text())) - SKILL_NAMES
    assert commands
    for command in commands:
        assert (REPO_ROOT / "scripts" / command).is_file(), command


def test_agents_file_names_only_existing_scripts() -> None:
    text = (REPO_ROOT / "AGENTS.md").read_text()
    for script in set(re.findall(r"`(scripts/eb-[a-z-]+)", text)):
        assert (REPO_ROOT / script).is_file(), script


def test_diagnose_skill_tells_log_lines_from_output_lines() -> None:
    text = (REPO_ROOT / ".github/skills/eb-diagnose/SKILL.md").read_text()
    steps = " ".join(text.split())
    assert "lines of the log" in steps
    assert "not line numbers of the log" in steps
    # The log that eb named comes before the newest log in the directory.
    assert steps.index("Results of the build") < steps.index("newest")
    # The notes whose signature is in the log come before a search by words.
    assert steps.index("`eb-kb-match <log>`") < steps.index('`eb-kb-search "')
    assert "not a diagnosis" in steps


def test_review_skill_checks_before_it_runs_eb() -> None:
    text = (REPO_ROOT / ".github/skills/eb-review/SKILL.md").read_text()
    steps = " ".join(text.split())
    # The file is checked without running it before EasyBuild executes it.
    assert steps.index("`eb-lint") < steps.index("`eb-dryrun")
    assert steps.index("`eb-dryrun") < steps.index("--fetch")
    assert "[code]" in steps
    assert "`partial`" in steps and "`errors-ignored`" in steps
    assert "Do not build" in steps
    assert "--check-style" not in steps
    # Which file is under review is settled before anything is checked.
    assert steps.index("`eb-kit which") < steps.index("`eb-lint <file>")
    # Every later command gets that file by its full path, so the file that
    # was checked is the file EasyBuild runs.
    assert "by its full path" in steps
    assert "`eb-lint <Name>" not in steps and "`eb-dryrun <Name>" not in steps


def test_bump_skill_copies_before_it_changes_and_checks_before_eb() -> None:
    text = (REPO_ROOT / ".github/skills/eb-bump/SKILL.md").read_text()
    steps = " ".join(text.split())
    # The starting file and the free target name are settled by priority.
    assert steps.index("`eb-kit which <Name>-<old") < steps.index(
        "`eb-kit which <Name>-<new"
    )
    # The new file is checked without running it before EasyBuild reads it.
    assert steps.index("`eb-lint <new file>") < steps.index("--inject-checksums")
    assert steps.index("--inject-checksums") < steps.index("`eb-review`")
    # A stale source file of another version must not give the checksum.
    assert "without the version in it" in steps
    assert "Never add `--force`" in steps
    assert ".bak_" in steps
    assert "Never overwrite" in steps
    assert "Do not build" in steps
    assert "--try-" not in steps


def test_scaffold_skill_looks_before_it_writes_and_checks_before_eb() -> None:
    text = (REPO_ROOT / ".github/skills/eb-scaffold/SKILL.md").read_text()
    steps = " ".join(text.split())
    # An existing recipe is looked for first; a newer version of it is a bump.
    assert steps.index("eb --search") < steps.index("Write the file")
    assert "`eb-bump`" in steps
    # The new file is checked without running it before EasyBuild reads it.
    assert steps.index("`eb-lint <new file>") < steps.index("--inject-checksums")
    assert steps.index("--inject-checksums") < steps.index("`eb-review`")
    # The source file name carries the version, so versions do not collide.
    assert "%(version)s" in steps
    assert "never from memory" in steps
    assert "Never overwrite" in steps
    assert "Never add `--force`" in steps
    assert "Do not build" in steps


def test_test_module_skill_checks_the_module_before_eb_runs_the_recipe() -> None:
    text = (REPO_ROOT / ".github/skills/eb-test-module/SKILL.md").read_text()
    steps = " ".join(text.split())
    # The cheap check that executes no recipe comes first.
    assert steps.index("`eb-check-module <module>") < steps.index("`eb-lint <file>")
    # The recipe is checked without running it before EasyBuild executes it.
    assert steps.index("`eb-lint <file>") < steps.index("--sanity-check-only")
    assert "`partial`" in steps and "`problems`" in steps and "`failed`" in steps
    # The sanity check looks below the install path of the kit only.
    assert "install prefix" in steps
    # A module that is not found is not searched for by changing the paths.
    assert "module avail" in steps
    # Nothing heavy on a login node, and the kit submits no jobs.
    assert "login node" in steps
    assert "sbatch" not in steps and "srun" not in steps
    assert "Do not build" in steps
    assert "--rebuild" in steps and "--force" in steps
