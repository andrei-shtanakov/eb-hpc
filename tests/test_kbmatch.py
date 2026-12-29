"""Tests for matching a failed build log against the knowledge base."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from ebkit.kbmatch import main
from helpers import ENV, write_note

LOGS = Path(__file__).parent / "fixtures" / "logs"
CHECKSUM_LOG = str(LOGS / "checksum-failed.log")
COMPILE_LOG = str(LOGS / "compile-failed.log")
SUCCESS_LOG = str(LOGS / "success-tail.log")


def issue(repo: Path, name: str, signature: str, extra: str = "") -> None:
    zone = "inbox" if name.startswith("inbox/") else "kb/issues"
    status = "draft" if zone == "inbox" else "verified"
    write_note(
        repo,
        f"{zone}/{Path(name).name}.md",
        f"type: issue\nstatus: {status}\neb_major: [5]\n"
        f'signature: "{signature}"\n{extra}',
        f"# Note {Path(name).name}\n",
    )


@pytest.fixture
def vault(repo: Path) -> Path:
    issue(repo, "checksum", "Checksum verification for", "software: copilot-cli")
    issue(repo, "undeclared", "undeclared (first use in this function)")
    issue(repo, "linker", "undefined reference to")
    return repo


def run(argv: list[str], repo: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    code = main(["--json", *argv], ENV, repo)
    out = capsys.readouterr().out
    assert code in (0, 1)
    return json.loads(out)


def paths(data: dict) -> list[str]:
    return [match["path"] for match in data["matches"]]


def test_signature_in_the_error_line_matches(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = run([CHECKSUM_LOG], vault, capsys)
    assert paths(data) == ["kb/issues/checksum.md"]
    match = data["matches"][0]
    assert match["found_in"] == "error"
    assert match["cautions"] == []
    assert data["status"] == "failed"


def test_signature_in_the_command_output_matches(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = run([COMPILE_LOG], vault, capsys)
    assert paths(data) == ["kb/issues/undeclared.md"]
    assert data["matches"][0]["found_in"] == "error"


def test_match_ignores_case_and_spacing(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    issue(vault, "spaced", "CHECKSUM   verification  FOR")
    data = run([CHECKSUM_LOG], vault, capsys)
    assert "kb/issues/spaced.md" in paths(data)


def test_signature_without_the_changing_parts_matches(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The path and the hash of the real error are left out of the signature.
    issue(vault, "bare", "Checksum verification for using failed")
    data = run([CHECKSUM_LOG], vault, capsys)
    bare = next(m for m in data["matches"] if m["path"] == "kb/issues/bare.md")
    assert bare["found_in"] == "error"


def test_words_far_apart_or_out_of_order_do_not_match(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    issue(vault, "reversed", "failed using verification Checksum")
    issue(vault, "far", "gcc -O2 inflate.c:642:13: error:")
    data = run([COMPILE_LOG], vault, capsys)
    assert "kb/issues/far.md" not in paths(data)
    assert "kb/issues/reversed.md" not in paths(run([CHECKSUM_LOG], vault, capsys))


def test_signature_elsewhere_in_the_log_ranks_below_the_error(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Line 1 of the compile log is far from the error and not in the excerpt.
    first = Path(COMPILE_LOG).read_text().splitlines()[0]
    words = " ".join(first.split()[-3:])
    issue(vault, "aaa-early", words)
    data = run([COMPILE_LOG], vault, capsys)
    assert paths(data) == ["kb/issues/undeclared.md", "kb/issues/aaa-early.md"]
    assert data["matches"][1]["found_in"] == "log"


def test_no_match_exits_1(vault: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (vault / "kb/issues/checksum.md").unlink()
    assert main([CHECKSUM_LOG], ENV, vault) == 1
    assert "no note" in capsys.readouterr().out


def test_log_without_error_matches_nothing(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    issue(vault, "everything", "copilot-cli")
    assert main([SUCCESS_LOG], ENV, vault) == 1
    out = capsys.readouterr().out
    assert "no error" in out
    assert "everything" not in out


def test_other_software_is_a_caution_and_ranks_lower(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    issue(vault, "aaa-other", "Checksum verification", "software: GROMACS")
    data = run([CHECKSUM_LOG], vault, capsys)
    assert paths(data) == ["kb/issues/checksum.md", "kb/issues/aaa-other.md"]
    assert any("GROMACS" in text for text in data["matches"][1]["cautions"])


def test_other_easybuild_major_is_a_caution(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_note(
        vault,
        "kb/issues/old.md",
        'type: issue\nstatus: verified\neb_major: [4]\nsignature: "statee undeclared"',
        "# Old note\n",
    )
    data = run([COMPILE_LOG], vault, capsys)
    old = next(m for m in data["matches"] if m["path"] == "kb/issues/old.md")
    assert any("EasyBuild 4" in text for text in old["cautions"])
    assert paths(data)[-1] == "kb/issues/old.md"


def test_expired_review_is_a_caution(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    issue(vault, "stale", "Checksum verification", "review_after: 2020-01-01")
    data = run([CHECKSUM_LOG], vault, capsys)
    stale = next(m for m in data["matches"] if m["path"] == "kb/issues/stale.md")
    assert any("2020-01-01" in text for text in stale["cautions"])


def test_drafts_only_on_request_and_after_verified_notes(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    issue(vault, "inbox/aaa-draft", "Checksum verification for")
    assert paths(run([CHECKSUM_LOG], vault, capsys)) == ["kb/issues/checksum.md"]
    data = run(["--include-inbox", CHECKSUM_LOG], vault, capsys)
    assert paths(data) == ["kb/issues/checksum.md", "inbox/aaa-draft.md"]
    assert main(["--include-inbox", CHECKSUM_LOG], ENV, vault) == 0
    assert "DRAFT" in capsys.readouterr().out


@pytest.mark.parametrize("status", ["archived", "deprecated"])
def test_outdated_notes_are_not_offered(
    vault: Path, capsys: pytest.CaptureFixture[str], status: str
) -> None:
    write_note(
        vault,
        "kb/issues/gone.md",
        f"type: issue\nstatus: {status}\neb_major: [5]\n"
        'signature: "Checksum verification"',
        "# Gone\n",
    )
    assert "kb/issues/gone.md" not in paths(run([CHECKSUM_LOG], vault, capsys))


@pytest.mark.parametrize("signature", ["", "failed", "  e r r  "])
def test_short_signature_never_matches(
    vault: Path, capsys: pytest.CaptureFixture[str], signature: str
) -> None:
    issue(vault, "short", signature)
    assert "kb/issues/short.md" not in paths(run([CHECKSUM_LOG], vault, capsys))


def test_text_output_names_note_and_reason(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([CHECKSUM_LOG], ENV, vault) == 0
    out = capsys.readouterr().out
    assert "kb/issues/checksum.md [issue, verified, eb5]" in out
    assert "Note checksum" in out
    assert "signature found in the error" in out
    assert "Checksum verification for" in out


def test_reads_the_log_from_stdin(
    vault: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(Path(CHECKSUM_LOG).read_text()))
    assert paths(run(["-"], vault, capsys)) == ["kb/issues/checksum.md"]


def test_control_characters_of_a_note_are_escaped(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_note(
        vault,
        "kb/issues/odd.md",
        'type: issue\nstatus: verified\neb_major: [5]\nsignature: "Checksum verif"',
        "# Odd \x1b[31m title\n",
    )
    assert main([CHECKSUM_LOG], ENV, vault) == 0
    out = capsys.readouterr().out
    assert "\x1b" not in out and "\\x1b" in out


def test_missing_log_is_an_error(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(vault / "nope.log")], ENV, vault) == 2
    assert "eb-kb-match:" in capsys.readouterr().err


def from_stdin(
    text: str,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> list[str]:
    monkeypatch.setattr("sys.stdin", io.StringIO(text))
    return paths(run(["-"], repo, capsys))


def test_repeated_words_are_matched_in_linear_time(
    vault: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Every word of the signature is in the text, but never in this order:
    # a matcher that tries every way to place the gaps would not finish.
    issue(vault, "slow", "aa " * 15 + "zz")
    text = "zz " + "aa " * 5000
    assert from_stdin(text, vault, capsys, monkeypatch) == []
    issue(vault, "fast", "aa " * 15 + "bb")
    text = "aa " * 5000 + "x y bb"
    assert from_stdin(text, vault, capsys, monkeypatch) == ["kb/issues/fast.md"]


@pytest.mark.parametrize("signature", ["Checksum " * 21, "Checksum" + "x" * 200])
def test_overlong_signature_never_matches(
    vault: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    signature: str,
) -> None:
    issue(vault, "long", signature)
    assert from_stdin(signature, vault, capsys, monkeypatch) == []
