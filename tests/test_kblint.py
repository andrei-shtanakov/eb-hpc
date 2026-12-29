"""Tests for the knowledge-base linter."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pytest
from ebkit.config import REPO_ROOT
from ebkit.kblint import main
from helpers import ENV, write_note

VERIFIED = (
    "type: issue\nstatus: verified\neb_major: [5]\n"
    'evidence: "PR #1"\nverified_at: 2026-12-01\nverified_by: alice\n'
    "review_after: 2027-06-01"
)
TODAY = ["--today", "2026-12-24"]


def lint(repo: Path, capsys: pytest.CaptureFixture[str], *extra: str) -> list[dict]:
    code = main(["--json", *TODAY, *extra], ENV, repo)
    data = json.loads(capsys.readouterr().out)
    assert code == (1 if data["errors"] else 0)
    return data["findings"]


def codes(findings: list[dict]) -> list[str]:
    return sorted(finding["code"] for finding in findings)


@pytest.fixture
def clean(repo: Path) -> Path:
    """A knowledge base with nothing to complain about."""
    write_note(
        repo,
        "kb/index.md",
        "type: moc\nstatus: verified",
        "# Index\n\n[a](issues/a.md)\n",
    )
    write_note(repo, "kb/issues/a.md", VERIFIED, "# A\n")
    write_note(
        repo,
        "inbox/draft.md",
        "type: issue\nstatus: draft\neb_major: [5]",
        "# Draft\n\n[a](../kb/issues/a.md)\n",
    )
    return repo


def test_clean_knowledge_base(clean: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert lint(clean, capsys) == []
    assert main(TODAY, ENV, clean) == 0
    assert "0 errors, 0 warnings" in capsys.readouterr().out


def test_empty_knowledge_base_is_fine(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert lint(repo, capsys) == []


@pytest.mark.parametrize(
    ("frontmatter", "code", "fragment"),
    [
        (
            "type: issue\nstatus: verified\neb_major: [5]\nstatuz: x",
            "unknown-key",
            "statuz",
        ),
        (VERIFIED.replace("type: issue", "type: bug"), "enum", "bug"),
        (VERIFIED.replace("status: verified", "status: done"), "enum", "done"),
        (VERIFIED.replace("eb_major: [5]", "eb_major: [3]"), "enum", "3"),
        (VERIFIED.replace("eb_major: [5]", "eb_major: 5"), "type", "eb_major"),
        (VERIFIED + "\ntags: easybuild", "type", "tags"),
        (VERIFIED + "\ngpu: maybe", "type", "gpu"),
        (VERIFIED.replace("eb_major: [5]\n", ""), "required", "eb_major"),
        ("status: verified", "required", "type"),
        (VERIFIED.replace("2027-06-01", "01.06.2027"), "date", "review_after"),
        (VERIFIED.replace("2027-06-01", "2027-13-01"), "date", "review_after"),
        (VERIFIED.replace('evidence: "PR #1"\n', ""), "verified", "evidence"),
        (VERIFIED.replace("status: verified", "status: draft"), "zone", "draft"),
        (VERIFIED + "\nversion: 2025.3", "quote", "version"),
        (VERIFIED + "\nversion: 12", "quote", "version"),
        (VERIFIED + "\nrelated:\n  - gone.md", "link", "gone.md"),
        (VERIFIED + "\nrelated:\n  - ../../inbox/draft.md", "draft-link", "inbox"),
    ],
)
def test_frontmatter_errors(
    clean: Path,
    capsys: pytest.CaptureFixture[str],
    frontmatter: str,
    code: str,
    fragment: str,
) -> None:
    write_note(clean, "kb/issues/a.md", frontmatter, "# A\n")
    findings = [f for f in lint(clean, capsys) if f["code"] == code]
    assert findings, code
    assert findings[0]["level"] == "error"
    assert findings[0]["path"] == "kb/issues/a.md"
    assert fragment in findings[0]["message"]
    assert findings[0]["line"] >= 1


def test_quoted_version_is_fine(
    clean: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_note(clean, "kb/issues/a.md", VERIFIED + '\nversion: "2025.3"', "# A\n")
    assert lint(clean, capsys) == []


def test_unreadable_frontmatter(
    clean: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (clean / "kb" / "issues" / "a.md").write_text("# no frontmatter\n")
    assert "frontmatter" in codes(lint(clean, capsys))


def test_draft_must_stay_in_inbox(
    clean: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_note(clean, "inbox/draft.md", VERIFIED, "# Draft\n")
    findings = lint(clean, capsys)
    assert [f["code"] for f in findings] == ["zone"]
    assert findings[0]["path"] == "inbox/draft.md"


def test_broken_body_link_reports_its_line(
    clean: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_note(clean, "kb/issues/a.md", VERIFIED, "# A\n\n[x](nope.md)\n")
    (finding,) = lint(clean, capsys)
    assert (finding["code"], finding["line"]) == ("link", 12)


def test_duplicate_aliases_and_titles(
    clean: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_note(clean, "kb/issues/a.md", VERIFIED + "\naliases: [Same Name]", "# A\n")
    write_note(
        clean,
        "kb/issues/b.md",
        VERIFIED + '\naliases: ["same name"]',
        "# B\n\n[a](a.md)\n",
    )
    write_note(
        clean,
        "kb/index.md",
        "type: moc\nstatus: verified",
        "# Index\n\n[a](issues/a.md) [b](issues/b.md)\n",
    )
    findings = lint(clean, capsys)
    assert codes(findings) == ["duplicate"]
    assert "kb/issues/a.md" in findings[0]["message"]


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("token: ghp_0123456789abcdefghijABCDEFGHIJ012345", "secret"),
        ("-----BEGIN OPENSSH PRIVATE KEY-----", "secret"),
        ("export API_KEY=abcd1234efgh5678", "secret"),
        ("password = hunter2hunter2", "secret"),
        ("DB_PASSWORD=hunter2hunter2", "secret"),
        ("config: password=hunter2hunter2", "secret"),
        ("https://host.example/?token=abcdefgh12345678", "secret"),
        ("--env=DB_PASSWORD=hunter2hunter2", "secret"),
        ("my-token: abcdefgh12345678", "secret"),
        ('"api_key": "abcdefgh12345678"', "secret"),
        ("password: <placeholder> password: hunter2hunter2", "secret"),
        ("password: <placeholder>hunter2hunter2", "secret"),
        ("AKIAIOSFODNN7EXAMPLE", "secret"),
        ("ssh to 10.12.0.7 first", "private-ip"),
        ("gateway 192.168.1.1", "private-ip"),
        ("node 172.20.3.4", "private-ip"),
    ],
)
def test_secrets_and_private_addresses(
    clean: Path, capsys: pytest.CaptureFixture[str], text: str, code: str
) -> None:
    write_note(clean, "kb/issues/a.md", VERIFIED, f"# A\n\n{text}\n")
    (finding,) = lint(clean, capsys)
    assert (finding["code"], finding["level"], finding["line"]) == (code, "error", 12)
    assert "ghp_0123456789" not in finding["message"]


def test_ordinary_text_is_not_a_secret(
    clean: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    body = (
        "# A\n\nSet the token in your shell. Build 172.50.1.1 of the lib.\n"
        "password: <your-password>\n"
        "token = ${EB_TOKEN} and API_KEY=$API_KEY_VALUE\n"
        "tokenizer: sentencepiece and compass: northwest\n"
        "Version 10.2.1.3 <!-- kb-lint: allow -->\n"
    )
    write_note(clean, "kb/issues/a.md", VERIFIED, body)
    assert lint(clean, capsys) == []


def test_warnings_do_not_fail_unless_strict(
    clean: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_note(
        clean,
        "kb/issues/lonely.md",
        VERIFIED.replace("2027-06-01", "2026-12-23"),
        "# Lonely\n",
    )
    findings = lint(clean, capsys)
    assert codes(findings) == ["expired", "orphan"]
    assert {f["level"] for f in findings} == {"warning"}
    assert main(TODAY, ENV, clean) == 0
    out = capsys.readouterr().out
    assert "kb/issues/lonely.md:8: warning expired" in out
    assert "0 errors, 2 warnings" in out
    assert main([*TODAY, "--strict"], ENV, clean) == 1


def test_bad_today_is_a_usage_error(repo: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--today", "yesterday"], ENV, repo)
    assert exc.value.code == 2


def test_knowledge_base_of_this_repository_is_clean(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for zone in ("kb", "inbox"):
        shutil.copytree(REPO_ROOT / zone, repo / zone)
    assert main([*TODAY, "--strict"], ENV, repo) == 0, capsys.readouterr().out


def test_templates_are_valid_drafts(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A template copied into the inbox must pass the linter as it is."""
    for index, template in enumerate(
        sorted((REPO_ROOT / "kb" / "templates").glob("*.md"))
    ):
        text = template.read_text().replace("# ", f"# {index} ", 1)
        (repo / "inbox").mkdir(exist_ok=True)
        (repo / "inbox" / template.name).write_text(text)
    findings = lint(repo, capsys)
    assert [f for f in findings if f["code"] != "required"] == []
    assert {f["message"] for f in findings} <= {
        "'software' is required",
        "'version' is required",
        "'toolchain' is required",
    }


def test_symlinked_note_is_rejected_and_not_read(
    clean: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text(
        "---\ntype: issue\n---\n# Outside\n\npassword = hunter2hunter2\n"
    )
    (clean / "kb" / "issues" / "link.md").symlink_to(outside)
    findings = lint(clean, capsys)
    assert [(f["path"], f["code"]) for f in findings] == [
        ("kb/issues/link.md", "symlink")
    ]


def test_secret_scan_stays_fast_on_hostile_lines(
    clean: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    body = (
        "# A\n\n"
        + "a_" * 40000
        + "\n"
        + "-" * 40000
        + "password\n"
        + "a=" * 40000
        + "\n"
    )
    write_note(clean, "kb/issues/a.md", VERIFIED, body)
    started = time.monotonic()
    assert lint(clean, capsys) == []
    assert time.monotonic() - started < 2


@pytest.mark.parametrize("signature", ["word " * 21, "x" * 201])
def test_overlong_signature_is_an_error(
    clean: Path, capsys: pytest.CaptureFixture[str], signature: str
) -> None:
    write_note(
        clean,
        "inbox/long.md",
        f'type: issue\nstatus: draft\neb_major: [5]\nsignature: "{signature}"',
        "# Long\n",
    )
    findings = lint(clean, capsys)
    assert codes(findings) == ["signature"]
    assert findings[0]["level"] == "error"
