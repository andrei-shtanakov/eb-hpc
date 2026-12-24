"""Tests for the environment built from the configuration."""

from __future__ import annotations

from pathlib import Path

from ebkit.config import ENV_KEYS, build_env, load_config
from helpers import ENV, write_local


def test_build_env_values(repo: Path) -> None:
    write_local(
        repo,
        "[modules]\nstandard_modulepath = /apps/modules/all:/apps/x\n"
        "dev_prefix = /scratch/dev\n",
    )
    env = build_env(load_config(repo, ENV))
    assert env == {
        "EASYBUILD_INSTALLPATH": "/scratch/dev",
        "EASYBUILD_INSTALLPATH_SOFTWARE": "/scratch/dev/software",
        "EASYBUILD_INSTALLPATH_MODULES": "/scratch/dev/modules",
        "EASYBUILD_REPOSITORYPATH": "/scratch/dev/ebfiles_repo",
        "EASYBUILD_SOURCEPATH": "/scratch/dev/sources",
        "EASYBUILD_BUILDPATH": "/scratch/dev/build",
        "EASYBUILD_TMP_LOGDIR": "/scratch/dev/logs",
        "EASYBUILD_FAILED_INSTALL_LOGS_PATH": "/scratch/dev/logs/failed",
        "EASYBUILD_ROBOT_PATHS": f"{repo}/easyconfigs:",
        "MODULEPATH": "/apps/modules/all:/apps/x:/scratch/dev/modules/all",
    }
    assert tuple(env) == ENV_KEYS


def test_no_standard_modulepath(repo: Path) -> None:
    env = build_env(load_config(repo, ENV))
    assert env["MODULEPATH"] == "/home/alice/eb-dev/modules/all"


def test_empty_extra_robot_paths_omits_variable(repo: Path) -> None:
    write_local(repo, "[easybuild]\nextra_robot_paths =\n")
    assert "EASYBUILD_ROBOT_PATHS" not in build_env(load_config(repo, ENV))


def test_sourcepath_list_keeps_order(repo: Path) -> None:
    write_local(repo, "[easybuild]\nsourcepath = /scratch/alice/src:/apps/sources\n")
    env = build_env(load_config(repo, ENV))
    assert env["EASYBUILD_SOURCEPATH"] == "/scratch/alice/src:/apps/sources"
