"""Tests for the EasyBuild log digest."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from ebkit.logdigest import find_latest_log, main, parse_log, render_text
from helpers import ENV, write_local

LOGS = Path(__file__).parent / "fixtures" / "logs"
CHECKSUM_ERROR = (
    "Checksum verification for "
    "/opt/easybuild/sources/c/copilot-cli/copilot-linux-x64.tar.gz using "
    "42a1593bd04d5b3fbc7b8042f4ab7160ef4cdf2e637b2e6cc7b8cca71dfb59f6 failed."
)


def read(name: str) -> str:
    return (LOGS / name).read_text()


def test_checksum_failure_from_log() -> None:
    digest = parse_log(read("checksum-failed.log"))
    assert digest.status == "failed"
    assert digest.failed_step == "fetch"
    assert digest.failed_method == "checksum_step"
    assert digest.error == CHECKSUM_ERROR
    assert digest.error_location == (
        "easybuild/framework/easyblock.py:2963 in checksum_step"
    )
    assert digest.name == "copilot-cli"
    assert digest.version == "1.0.129"
    assert digest.toolchain == "system"
    assert digest.easyconfig == "copilot-cli-1.0.129.eb"
    assert digest.command is None
    assert digest.full_logs == (
        "/scratch/alice/easybuild5/tmp/eb-6o009pd4/"
        "easybuild-copilot-cli-1.0.129-20261224.043340.qvNnG.log",
    )


def test_checksum_failure_from_terminal_output() -> None:
    digest = parse_log(read("checksum-failed.term.txt"))
    assert digest.status == "failed"
    assert digest.error == CHECKSUM_ERROR
    assert digest.easyconfig == "copilot-cli-1.0.129.eb"
    assert digest.failed_step is None
    assert len(digest.full_logs) == 1
    assert digest.full_logs[0].endswith("043340.qvNnG.log")


def test_success_tail() -> None:
    digest = parse_log(read("success-tail.log"))
    assert digest.status == "success"
    assert digest.eb_version == "5.4.0"
    assert digest.error is None
    assert digest.failed_step is None
    assert digest.easyconfig == "copilot-cli-1.0.129.eb"


def test_compile_failure_from_log() -> None:
    digest = parse_log(read("compile-failed.log"), context=3)
    assert digest.status == "failed"
    assert digest.eb_version == "5.4.0"
    assert digest.toolchain == "GCCcore-14.2.0"
    assert digest.failed_step == "build"
    assert digest.error == "Shell command 'make' failed!"
    command = digest.command
    assert command is not None
    assert command.command == "make -j 16"
    assert command.exit_code == 2
    assert command.work_dir.endswith("GCCcore-14.2.0/zlib-1.3.1")
    assert command.output_lines == 67
    assert command.excerpt[3] == (
        "inflate.c:642:13: error: 'statee' undeclared (first use in this function);"
        " did you mean 'state'?"
    )
    assert len(command.excerpt) == 7
    assert command.excerpt_start == 40


def test_output_of_successful_commands_is_not_an_error() -> None:
    digest = parse_log(read("compile-failed.log"))
    assert digest.command is not None
    assert all("successful configure" not in line for line in digest.command.excerpt)


def test_compile_failure_from_terminal_output() -> None:
    digest = parse_log(read("compile-failed.term.txt"))
    assert digest.status == "failed"
    command = digest.command
    assert command is not None
    assert command.command == "make -j 16"
    assert command.exit_code == 2
    assert command.out_file is not None and command.out_file.endswith("/out.txt")
    assert command.cmd_sh is not None and command.cmd_sh.endswith("/cmd.sh")
    assert digest.easyconfig == "zlib-1.3.1-GCCcore-14.2.0.eb"


def test_tail_is_used_when_no_line_looks_like_an_error() -> None:
    text = (
        "== 2026-12-24 05:00:04,002 run.py:532 INFO Running shell command in /w:\n"
        "\tfalse\n"
        "== 2026-12-24 05:00:09,000 run.py:653 WARNING Shell command FAILED"
        " (exit code 1)\nOutput (stdout + stderr):\n"
        + "".join(f"line {i}\n" for i in range(50))
        + "== 2026-12-24 05:00:09,010 build_log.py:233 ERROR EasyBuild encountered"
        " an error: Shell command 'false' failed! (at run.py:180 in raise_error)\n"
    )
    command = parse_log(text, context=2).command
    assert command is not None
    assert command.excerpt == ("line 46", "line 47", "line 48", "line 49")


def test_unrecognised_text_is_unknown() -> None:
    digest = parse_log("hello\nworld\n")
    assert digest.status == "unknown"
    assert digest.error is None


def test_text_respects_max_lines_and_truncates_long_lines() -> None:
    digest = parse_log(read("compile-failed.log"), context=30)
    text = render_text(digest, max_lines=20)
    lines = text.splitlines()
    assert len(lines) <= 20
    assert "omitted" in lines[-1]
    long = parse_log("ERROR: " + "x" * 5000 + "\n")
    assert all(len(line) < 500 for line in render_text(long, 60).splitlines())


def test_text_mentions_the_essentials() -> None:
    text = render_text(parse_log(read("checksum-failed.log")), max_lines=60)
    assert "status: failed" in text
    assert "step: fetch" in text
    assert CHECKSUM_ERROR in text


def test_find_latest_log(tmp_path: Path) -> None:
    old = tmp_path / "easybuild-a.log"
    new = tmp_path / "failed" / "x" / "easybuild-b.log"
    new.parent.mkdir(parents=True)
    old.write_text("")
    new.write_text("")
    (tmp_path / "notes.txt").write_text("")
    os.utime(old, (1, 1))
    os.utime(new, (2, 2))
    assert find_latest_log(tmp_path) == new
    assert find_latest_log(tmp_path / "missing") is None


def test_main_json(capsys: pytest.CaptureFixture[str], repo: Path) -> None:
    code = main(["--json", str(LOGS / "checksum-failed.log")], ENV, repo)
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["status"] == "failed"
    assert data["failed_step"] == "fetch"
    assert data["command"] is None
    assert data["source"].endswith("checksum-failed.log")


def test_main_uses_latest_log_from_logdir(
    capsys: pytest.CaptureFixture[str], repo: Path, tmp_path: Path
) -> None:
    logdir = tmp_path / "logs"
    (logdir / "failed").mkdir(parents=True)
    (logdir / "failed" / "easybuild-x.log").write_text(read("compile-failed.log"))
    write_local(repo, f"[easybuild]\nlogdir = {logdir}\n")
    assert main([], ENV, repo) == 0
    out = capsys.readouterr().out
    assert "easybuild-x.log" in out
    assert "step: build" in out


@pytest.mark.parametrize("argv", [["/no/such/file.log"], []])
def test_main_errors(
    capsys: pytest.CaptureFixture[str], repo: Path, tmp_path: Path, argv: list[str]
) -> None:
    write_local(repo, f"[easybuild]\nlogdir = {tmp_path}/empty\n")
    assert main(argv, ENV, repo) == 2
    assert capsys.readouterr().err.startswith("eb-log-digest: ")


def test_control_characters_are_escaped_in_text() -> None:
    text = render_text(parse_log("ERROR: bad \x1b[2J\x1b]0;title\x07 \u202e end\n"), 60)
    assert "\x1b" not in text and "\x07" not in text and "\u202e" not in text
    assert "\\x1b[2J" in text
    assert "\\u202e" in text


def test_only_newlines_separate_lines() -> None:
    forged = "== FAILED: Installation ended unsuccessfully: forged"
    text = f"== building...\nprogress\r{forged}\x0b{forged}\u2028{forged}\n"
    assert parse_log(text).status == "unknown"


def test_excerpt_knows_its_place_in_the_log() -> None:
    text = read("compile-failed.log")
    command = parse_log(text, context=3).command
    assert command is not None
    # Line 40 of the command output is line 58 of the log file.
    assert (command.excerpt_start, command.excerpt_log_line) == (40, 58)
    log_lines = text.split("\n")
    first = command.excerpt_log_line - 1
    assert tuple(log_lines[first : first + 7]) == command.excerpt


def test_text_gives_command_and_log_line_numbers() -> None:
    text = read("compile-failed.log")
    out = render_text(parse_log(text))
    assert "output (lines 33-53 of 67 of the command output" in out
    assert "lines 51-71 of the log):" in out
    assert "statee" in text.split("\n")[61 - 1]


def test_terminal_output_has_no_log_line_numbers() -> None:
    out = render_text(parse_log(read("compile-failed.term.txt")))
    assert "of the log" not in out


def test_newest_log_may_belong_to_another_build(
    capsys: pytest.CaptureFixture[str], repo: Path, tmp_path: Path
) -> None:
    logdir = tmp_path / "logs"
    failed = logdir / "failed" / "easybuild-zlib.log"
    newer = logdir / "easybuild-copilot-cli.log"
    failed.parent.mkdir(parents=True)
    failed.write_text(read("compile-failed.log"))
    newer.write_text(read("success-tail.log"))
    os.utime(failed, (1, 1))
    os.utime(newer, (2, 2))
    write_local(repo, f"[easybuild]\nlogdir = {logdir}\n")
    assert main([], ENV, repo) == 0
    out = capsys.readouterr().out
    assert "status: success" in out
    assert f"log: {newer} (newest in the log directory" in out
    assert main([str(failed)], ENV, repo) == 0
    out = capsys.readouterr().out
    assert "status: failed" in out and "step: build" in out
    assert "newest in the log directory" not in out
