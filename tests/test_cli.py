"""Tests for the eb-kit command line."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from ebkit.cli import main
from ebkit.config import ENV_KEYS, REPO_ROOT
from helpers import ENV, hide_shared_ancestors, write_local

RUN_ENV = {**ENV, "PATH": os.environ["PATH"]}


@pytest.fixture(autouse=True)
def build_dir(repo: Path, tmp_path: Path) -> Path:
    """Point the build directory at a place the tests may create."""
    path = tmp_path / "build"
    write_local(repo, f"[easybuild]\nbuildpath = {path}\n")
    return path


def test_show_json(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["show", "--json"], ENV, repo) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["dev_prefix"] == "/home/alice/eb-dev"
    assert data["config_files"][0] == str(repo / "eb-kit.ini")
    assert data["standard_modulepath"] == []
    assert data["sourcepath"] == ["/home/alice/eb-dev/sources"]
    assert data["env"]["EASYBUILD_INSTALLPATH"] == "/home/alice/eb-dev"
    assert set(data) == {
        "config_files",
        "kb_dir",
        "inbox_dir",
        "standard_modulepath",
        "dev_prefix",
        "sourcepath",
        "buildpath",
        "logdir",
        "extra_robot_paths",
        "easybuild_options",
        "env",
    }


def test_show_text_lists_every_env_key(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["show"], ENV, repo) == 0
    out = capsys.readouterr().out
    assert all(key in out for key in ENV_KEYS)
    assert "dev_prefix = /home/alice/eb-dev" in out


def test_env_is_safe_to_eval(
    repo: Path, build_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_local(
        repo,
        f"[modules]\ndev_prefix = /scratch/my dev's\n"
        f"[easybuild]\nbuildpath = {build_dir}\n",
    )
    assert main(["env"], ENV, repo) == 0
    exports = capsys.readouterr().out
    assert all(line.startswith("export ") for line in exports.splitlines())
    result = subprocess.run(
        ["sh", "-c", exports + 'printf %s "$EASYBUILD_INSTALLPATH"'],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout == "/scratch/my dev's"


def test_run_sets_env_and_returns_exit_code(repo: Path) -> None:
    script = 'test "$EASYBUILD_INSTALLPATH" = /home/alice/eb-dev && exit 7'
    assert main(["run", "--", "sh", "-c", script], RUN_ENV, repo) == 7


def test_run_overrides_preexisting_easybuild_var(repo: Path) -> None:
    env = {**RUN_ENV, "EASYBUILD_INSTALLPATH": "/prod"}
    script = 'test "$EASYBUILD_INSTALLPATH" = /home/alice/eb-dev'
    assert main(["run", "--", "sh", "-c", script], env, repo) == 0


def test_run_keeps_other_environment(repo: Path) -> None:
    env = {**RUN_ENV, "KEEP_ME": "1"}
    assert main(["run", "--", "sh", "-c", 'test "$KEEP_ME" = 1'], env, repo) == 0


def test_run_passes_option_like_arguments(repo: Path) -> None:
    script = 'test "$0" = --json && exit 3'
    assert main(["run", "--", "sh", "-c", script, "--json"], RUN_ENV, repo) == 3


def test_run_reports_death_by_signal(repo: Path) -> None:
    assert main(["run", "--", "sh", "-c", "kill -TERM $$"], RUN_ENV, repo) == 143


def test_run_unknown_command(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "--", "no-such-command-xyz"], RUN_ENV, repo) == 127
    assert "no-such-command-xyz" in capsys.readouterr().err


def test_config_error_exits_2(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_local(repo, "[modulez]\n")
    assert main(["run", "--", "true"], RUN_ENV, repo) == 2
    assert capsys.readouterr().err.startswith("eb-kit: ")


def test_run_overrides_inherited_install_subpaths(repo: Path) -> None:
    env = {**RUN_ENV, "EASYBUILD_INSTALLPATH_MODULES": "/apps/modules"}
    script = 'test "$EASYBUILD_INSTALLPATH_MODULES" = /home/alice/eb-dev/modules'
    assert main(["run", "--", "sh", "-c", script], env, repo) == 0


def test_run_creates_private_build_dir(repo: Path, build_dir: Path) -> None:
    assert main(["run", "--", "true"], RUN_ENV, repo) == 0
    assert build_dir.stat().st_mode & 0o777 == 0o700


def test_run_refuses_unsafe_build_dir(
    repo: Path, build_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    build_dir.mkdir()
    build_dir.chmod(0o777)
    assert main(["run", "--", "true"], RUN_ENV, repo) == 2
    assert "buildpath" in capsys.readouterr().err


def test_env_refuses_unsafe_build_dir(
    repo: Path, build_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    build_dir.mkdir()
    build_dir.chmod(0o777)
    assert main(["env"], ENV, repo) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "buildpath" in captured.err


def test_run_exports_the_physical_build_path(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_shared_ancestors(monkeypatch, tmp_path)
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    (tmp_path / "link").symlink_to(real)
    write_local(repo, f"[easybuild]\nbuildpath = {tmp_path}/link/eb-build\n")
    script = f'test "$EASYBUILD_BUILDPATH" = "{real.resolve()}/eb-build"'
    assert main(["run", "--", "sh", "-c", script], RUN_ENV, repo) == 0


def test_show_does_not_create_build_dir(repo: Path, build_dir: Path) -> None:
    assert main(["show"], ENV, repo) == 0
    assert not build_dir.exists()


def test_run_without_command_is_usage_error(repo: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["run"], ENV, repo)
    assert exc.value.code == 2


def test_entry_point_script(tmp_path: Path) -> None:
    local = tmp_path / "empty.ini"
    local.write_text("")
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "USER": "alice"}
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "eb-kit"), "show", "--json"],
        capture_output=True,
        text=True,
        cwd="/",
        env={**env, "EB_KIT_CONFIG": str(local)},
    )
    assert result.returncode == 0, result.stderr
    assert "dev_prefix" in json.loads(result.stdout)


def test_show_lists_easybuild_options(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_local(repo, "[easybuild-options]\noptarch = GENERIC\n")
    assert main(["show"], ENV, repo) == 0
    out = capsys.readouterr().out
    assert "EASYBUILD_OPTARCH=GENERIC" in out
    assert main(["show", "--json"], ENV, repo) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["easybuild_options"] == {"optarch": "GENERIC"}
