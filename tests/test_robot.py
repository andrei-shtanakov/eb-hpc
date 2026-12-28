"""Tests for finding an easyconfig the way EasyBuild does."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from ebkit import robot
from ebkit.cli import main as kit_main
from ebkit.config import load_config
from ebkit.eblint import main as lint_main
from ebkit.robot import locate, search_path
from helpers import ENV, write_local
from test_eblint import GOOD, GOOD_NAME, write_eb


def eb_showing(directory: Path, paths: str, code: int = 0) -> dict[str, str]:
    """Create a fake ``eb`` whose --show-config lists ``paths``."""
    bindir = directory / "bin"
    bindir.mkdir()
    script = bindir / "eb"
    script.write_text(
        "#!/bin/sh\n"
        f'echo "$@" > {directory}/args\n'
        "echo '# Current EasyBuild configuration'\n"
        "echo 'buildpath      (E) = /dev/shm'\n"
        f"echo 'robot-paths    (E) = {paths}'\n"
        f"exit {code}\n"
    )
    script.chmod(0o755)
    return {**ENV, "PATH": f"{bindir}{os.pathsep}/usr/bin{os.pathsep}/bin"}


@pytest.fixture
def trees(repo: Path, tmp_path: Path) -> tuple[Path, Path]:
    """A site tree and a standard tree; the site tree is configured first."""
    site, standard = tmp_path / "site", tmp_path / "standard"
    site.mkdir()
    standard.mkdir()
    write_local(repo, f"[easybuild]\nextra_robot_paths = {site}\n")
    return site, standard


def test_locate_takes_the_first_path_in_order(trees: tuple[Path, Path]) -> None:
    site, standard = trees
    low = write_eb(standard / "z" / "zlib")
    high = write_eb(site / "z" / "zlib")
    assert locate(GOOD_NAME, [site, standard]) == [high, low]
    assert locate(GOOD_NAME, [standard, site]) == [low, high]


def test_locate_skips_the_directories_easybuild_skips(tmp_path: Path) -> None:
    for hidden in (".git", ".svn", "__archive__"):
        write_eb(tmp_path / hidden / "z")
    assert locate(GOOD_NAME, [tmp_path, tmp_path / "missing"]) == []


def test_search_path_comes_from_easybuild(
    repo: Path, trees: tuple[Path, Path], tmp_path: Path
) -> None:
    site, standard = trees
    environ = eb_showing(tmp_path, f"{site}, {standard}")
    found = search_path(load_config(repo, environ), environ)
    assert found.paths == (site, standard)
    assert found.complete
    assert (tmp_path / "args").read_text().strip() == "--show-config"


def test_search_path_without_eb_says_to_load_the_module(
    repo: Path, trees: tuple[Path, Path]
) -> None:
    site, _ = trees
    environ = dict(ENV, PATH="/usr/bin:/bin")
    found = search_path(load_config(repo, environ), environ)
    assert found.paths == (site,)
    assert not found.complete
    assert "the eb command was not found" in found.reason
    assert "module load EasyBuild" in found.reason


def test_search_path_names_the_exit_code_of_eb(
    repo: Path, trees: tuple[Path, Path], tmp_path: Path
) -> None:
    site, standard = trees
    environ = eb_showing(tmp_path, str(standard), 3)
    found = search_path(load_config(repo, environ), environ)
    assert found.paths == (site,)
    assert not found.complete
    assert found.reason == "eb --show-config ended with exit code 3"


def test_search_path_names_a_missing_robot_paths_line(
    repo: Path, trees: tuple[Path, Path], tmp_path: Path
) -> None:
    environ = eb_showing(tmp_path, "/unused")
    script = tmp_path / "bin" / "eb"
    script.write_text("#!/bin/sh\necho 'buildpath      (E) = /dev/shm'\n")
    found = search_path(load_config(repo, environ), environ)
    assert not found.complete
    assert found.reason == "eb --show-config printed no robot-paths line"


def test_search_path_names_a_timeout(
    repo: Path,
    trees: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environ = eb_showing(tmp_path, "/unused")
    (tmp_path / "bin" / "eb").write_text("#!/bin/sh\nexec sleep 5\n")
    monkeypatch.setattr(robot, "SHOW_CONFIG_TIMEOUT", 0.2)
    found = search_path(load_config(repo, environ), environ)
    assert not found.complete
    assert found.reason == "eb --show-config did not finish in 0.2 seconds"


def test_a_complete_search_path_has_no_reason(
    repo: Path, trees: tuple[Path, Path], tmp_path: Path
) -> None:
    site, standard = trees
    environ = eb_showing(tmp_path, f"{site}, {standard}")
    found = search_path(load_config(repo, environ), environ)
    assert found.complete
    assert found.reason == ""


def test_which_prints_the_winner_and_what_it_shadows(
    repo: Path,
    trees: tuple[Path, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site, standard = trees
    low = write_eb(standard / "z" / "zlib")
    high = write_eb(site / "z" / "zlib")
    monkeypatch.chdir(tmp_path)
    environ = eb_showing(tmp_path, f"{site}, {standard}")
    assert kit_main(["which", GOOD_NAME], environ, repo) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [f"{GOOD_NAME}: {high}", f"  shadowed: {low}"]


def test_which_prefers_a_file_in_the_current_directory(
    repo: Path,
    trees: tuple[Path, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site, standard = trees
    high = write_eb(site / "z" / "zlib")
    here = write_eb(tmp_path / "work")
    monkeypatch.chdir(here.parent)
    environ = eb_showing(tmp_path, f"{site}, {standard}")
    assert kit_main(["which", GOOD_NAME], environ, repo) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [f"{GOOD_NAME}: {here.resolve()}", f"  shadowed: {high}"]


def test_which_reports_a_missing_file_and_an_incomplete_search(
    repo: Path,
    trees: tuple[Path, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    environ = dict(ENV, PATH="/usr/bin:/bin")
    assert kit_main(["which", GOOD_NAME], environ, repo) == 1
    captured = capsys.readouterr()
    assert captured.out == f"{GOOD_NAME}: not found\n"
    assert "only the robot paths of the kit configuration" in captured.err
    assert "the eb command was not found" in captured.err
    assert "module load EasyBuild" in captured.err


@pytest.mark.parametrize("name", ["../x.eb", "dir/x.eb", "--robot", "x.txt"])
def test_which_refuses_anything_but_a_bare_name(
    repo: Path, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert kit_main(["which", "--", name], ENV, repo) == 2
    assert "bare easyconfig file name" in capsys.readouterr().err


def test_lint_resolves_a_bare_name_by_priority(
    repo: Path,
    trees: tuple[Path, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site, standard = trees
    write_eb(standard / "z" / "zlib", GOOD.replace("moduleclass = 'lib'\n", ""))
    high = write_eb(site / "z" / "zlib")
    monkeypatch.chdir(tmp_path)
    environ = eb_showing(tmp_path, f"{site}, {standard}")
    assert lint_main([GOOD_NAME], environ, repo) == 0
    out = capsys.readouterr().out
    assert f"{GOOD_NAME}: {high}" in out
    assert "1 file, 0 errors, 0 warnings" in out


def test_lint_reports_a_bare_name_that_is_nowhere(
    repo: Path,
    trees: tuple[Path, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    environ = eb_showing(tmp_path, "/nonexistent")
    assert lint_main([GOOD_NAME], environ, repo) == 1
    out = capsys.readouterr().out
    assert "not found in the robot search path" in out
    assert "0 files, 1 error, 0 warnings" in out


def test_lint_says_why_the_search_was_incomplete(
    repo: Path,
    trees: tuple[Path, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    environ = dict(ENV, PATH="/usr/bin:/bin")
    assert lint_main([GOOD_NAME], environ, repo) == 1
    out = capsys.readouterr().out
    assert "the eb command was not found" in out
    assert "only the robot paths of the kit configuration" in out


def test_search_path_runs_eb_away_from_the_callers_directory(
    repo: Path,
    trees: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site, standard = trees
    work = tmp_path / "work"
    work.mkdir()
    planted = work / "eb"
    planted.write_text(f"#!/bin/sh\ntouch {tmp_path}/planted\n")
    planted.chmod(0o755)
    monkeypatch.chdir(work)
    environ = eb_showing(tmp_path, f"{site}, {standard}")
    script = tmp_path / "bin" / "eb"
    script.write_text(
        script.read_text().replace(
            "exit 0", f'pwd > {tmp_path}/cwd\necho "$PATH" > {tmp_path}/path'
        )
    )
    environ["PATH"] = f".{os.pathsep}{os.pathsep}{environ['PATH']}"
    environ["PYTHONPATH"] = f"{os.pathsep}lib"
    found = search_path(load_config(repo, environ), environ)
    assert found.complete
    assert not (tmp_path / "planted").exists()
    assert Path((tmp_path / "cwd").read_text().strip()).resolve() != work.resolve()
    entries = (tmp_path / "path").read_text().strip().split(os.pathsep)
    assert all(os.path.isabs(entry) for entry in entries)


def test_which_refuses_two_files_in_one_robot_path(
    repo: Path,
    trees: tuple[Path, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site, standard = trees
    first = write_eb(site / "a")
    second = write_eb(site / "b")
    low = write_eb(standard / "z")
    monkeypatch.chdir(tmp_path)
    environ = eb_showing(tmp_path, f"{site}, {standard}")
    assert kit_main(["which", GOOD_NAME], environ, repo) == 1
    assert capsys.readouterr().out.splitlines() == [
        f"{GOOD_NAME}: ambiguous, several files of this name in one robot path",
        f"  candidate: {first}",
        f"  candidate: {second}",
        f"  shadowed: {low}",
    ]


def test_lint_refuses_two_files_in_one_robot_path(
    repo: Path,
    trees: tuple[Path, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site, standard = trees
    write_eb(site / "a")
    write_eb(site / "b")
    monkeypatch.chdir(tmp_path)
    environ = eb_showing(tmp_path, f"{site}, {standard}")
    assert lint_main([GOOD_NAME], environ, repo) == 1
    out = capsys.readouterr().out
    assert "several files of this name in one robot path" in out
    assert "0 files, 1 error, 0 warnings" in out


def test_locate_follows_links_as_easybuild_does(tmp_path: Path) -> None:
    outside = write_eb(tmp_path / "outside" / "z")
    top = tmp_path / "top"
    top.mkdir()
    (top / "linked").symlink_to(outside.parent.parent, target_is_directory=True)
    (top / "loop").symlink_to(top, target_is_directory=True)
    direct = write_eb(top)
    assert locate(GOOD_NAME, [top]) == [direct, top / "linked" / "z" / GOOD_NAME]
