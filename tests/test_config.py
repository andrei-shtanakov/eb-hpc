"""Tests for reading and validating the eb-kit configuration."""

from __future__ import annotations

from pathlib import Path

import pytest
from ebkit.config import ConfigError, load_config
from helpers import ENV, write_local


def test_defaults(repo: Path) -> None:
    cfg = load_config(repo, ENV)
    assert cfg.kb_dir == repo / "kb"
    assert cfg.inbox_dir == repo / "inbox"
    assert cfg.dev_prefix == Path("/home/alice/eb-dev")
    assert cfg.dev_modulepath == Path("/home/alice/eb-dev/modules/all")
    assert cfg.sourcepath == (Path("/home/alice/eb-dev/sources"),)
    assert cfg.buildpath == Path("/home/alice/eb-dev/build")
    assert cfg.extra_robot_paths == (repo / "easyconfigs",)
    assert cfg.logdir == Path("/home/alice/eb-dev/logs")
    assert cfg.standard_modulepath == ()
    assert cfg.config_files == (repo / "eb-kit.ini",)


def test_local_overrides_and_interpolation_follows(repo: Path) -> None:
    write_local(repo, "[modules]\ndev_prefix = /scratch/alice/dev\n")
    cfg = load_config(repo, ENV)
    assert cfg.dev_prefix == Path("/scratch/alice/dev")
    assert cfg.sourcepath == (Path("/scratch/alice/dev/sources"),)
    assert cfg.config_files == (repo / "eb-kit.ini", repo / "eb-kit.local.ini")


def test_config_env_var_replaces_local_file(repo: Path, tmp_path: Path) -> None:
    write_local(repo, "[modules]\ndev_prefix = /ignored\n")
    other = tmp_path / "other.ini"
    other.write_text("[modules]\ndev_prefix = /chosen\n")
    cfg = load_config(repo, {**ENV, "EB_KIT_CONFIG": str(other)})
    assert cfg.dev_prefix == Path("/chosen")
    assert cfg.config_files == (repo / "eb-kit.ini", other)


def test_standard_modulepath_from_config_list(repo: Path) -> None:
    write_local(
        repo, "[modules]\nstandard_modulepath = /apps/modules/all:/apps/extra\n"
    )
    cfg = load_config(repo, {**ENV, "MODULEPATH": "/other"})
    assert cfg.standard_modulepath == (
        Path("/apps/modules/all"),
        Path("/apps/extra"),
    )


def test_standard_modulepath_from_environ(repo: Path) -> None:
    env = {**ENV, "MODULEPATH": "/apps/modules/all::/apps/extra:/apps/extra:"}
    assert load_config(repo, env).standard_modulepath == (
        Path("/apps/modules/all"),
        Path("/apps/extra"),
    )


def test_environ_modulepath_drops_dev_entry(repo: Path) -> None:
    env = {
        **ENV,
        "MODULEPATH": "/apps/modules/all:/home/alice/eb-dev/modules/all",
    }
    assert load_config(repo, env).standard_modulepath == (Path("/apps/modules/all"),)


def test_environ_value_with_dollar_is_harmless(repo: Path) -> None:
    load_config(repo, {**ENV, "PS1": "$ ", "X": "a${b"})


@pytest.mark.parametrize(
    ("local", "fragment"),
    [
        ("[modules]\ndev_prefx = /x\n", "dev_prefx"),
        ("[modulez]\ndev_prefix = /x\n", "modulez"),
        ("[env]\nUSER = bob\n", "env"),
        ("[easybuild]\nbuildpath = ${env:NOPE}/b\n", "NOPE"),
        ("[modules]\ndev_prefix =\n", "dev_prefix"),
        ("not an ini file\n", "eb-kit.local.ini"),
        ("[modules]\ndev_prefix = /a:/b\n", "dev_prefix"),
        ("[easybuild]\nbuildpath = /a:/b\n", "buildpath"),
        ("[DEFAULT]\ndev_prefix = /x\n", "DEFAULT"),
        ("[modules]\ndev_prefix = ~no-such-user-xyz/dev\n", "dev_prefix"),
    ],
)
def test_bad_local_config(repo: Path, local: str, fragment: str) -> None:
    write_local(repo, local)
    with pytest.raises(ConfigError, match=fragment):
        load_config(repo, ENV)


@pytest.mark.parametrize(
    "dev", ["/apps/modules/all", "/apps/modules/all/mine", "/apps"]
)
def test_dev_prefix_must_be_separate(repo: Path, dev: str) -> None:
    write_local(
        repo,
        f"[modules]\nstandard_modulepath = /apps/modules/all\ndev_prefix = {dev}\n",
    )
    with pytest.raises(ConfigError, match="dev_prefix"):
        load_config(repo, ENV)


def test_missing_base_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="eb-kit.ini"):
        load_config(tmp_path, ENV)


def test_missing_file_named_by_env_var(repo: Path) -> None:
    with pytest.raises(ConfigError, match="nope.ini"):
        load_config(repo, {**ENV, "EB_KIT_CONFIG": "/nope.ini"})


def test_empty_environment_variable_counts_as_unset(repo: Path) -> None:
    write_local(repo, "[modules]\ndev_prefix = ${env:SCRATCH}/dev\n")
    with pytest.raises(ConfigError, match="SCRATCH"):
        load_config(repo, {**ENV, "SCRATCH": ""})


@pytest.mark.parametrize("key", ["sourcepath", "buildpath", "logdir"])
def test_build_dirs_must_not_be_in_standard_path(repo: Path, key: str) -> None:
    write_local(
        repo,
        "[modules]\nstandard_modulepath = /apps/modules/all\n"
        f"[easybuild]\n{key} = /apps/modules/all/x\n",
    )
    with pytest.raises(ConfigError, match=key):
        load_config(repo, ENV)


@pytest.mark.parametrize("link", ["modules", "software"])
def test_symlink_inside_dev_prefix_into_standard_path(
    repo: Path, tmp_path: Path, link: str
) -> None:
    standard = tmp_path / "apps"
    dev = tmp_path / "dev"
    standard.mkdir()
    dev.mkdir()
    (dev / link).symlink_to(standard)
    write_local(
        repo,
        f"[modules]\nstandard_modulepath = {standard}/all\ndev_prefix = {dev}\n",
    )
    with pytest.raises(ConfigError, match="dev_prefix"):
        load_config(repo, ENV)


def test_environ_modulepath_drops_everything_under_dev_prefix(repo: Path) -> None:
    env = {
        **ENV,
        "MODULEPATH": "/home/alice/eb-dev/modules/Compiler/GCC/14:/apps/modules/all",
    }
    assert load_config(repo, env).standard_modulepath == (Path("/apps/modules/all"),)


def test_sourcepath_is_a_list_and_only_the_first_entry_is_written(
    repo: Path,
) -> None:
    write_local(
        repo,
        "[modules]\nstandard_modulepath = /apps/modules/all\n"
        "[easybuild]\nsourcepath = /scratch/alice/sources:/apps\n",
    )
    cfg = load_config(repo, ENV)
    assert cfg.sourcepath == (Path("/scratch/alice/sources"), Path("/apps"))


def test_robot_path_may_point_to_a_sibling_checkout(repo: Path) -> None:
    write_local(repo, "[easybuild]\nextra_robot_paths = ../site-ec:easyconfigs\n")
    cfg = load_config(repo, ENV)
    assert cfg.extra_robot_paths == (repo.parent / "site-ec", repo / "easyconfigs")


@pytest.mark.parametrize(
    ("key", "fragment"),
    [
        ("installpath", "is set by the kit"),
        ("installpath-modules", "is set by the kit"),
        ("sourcepath", "is set by the kit"),
        ("buildpath", "is set by the kit"),
        ("robot-paths", "is set by the kit"),
        ("tmp-logdir", "is set by the kit"),
        ("prefix", "is set by the kit"),
        ("OPTARCH", "not an EasyBuild option name"),
        ("opt_arch", "not an EasyBuild option name"),
        ("-x", "not an EasyBuild option name"),
    ],
)
def test_bad_easybuild_option_name(repo: Path, key: str, fragment: str) -> None:
    write_local(repo, f"[easybuild-options]\n{key} = value\n")
    with pytest.raises(ConfigError, match=fragment):
        load_config(repo, ENV)


@pytest.mark.parametrize("value", ["", "one\n  two"])
def test_bad_easybuild_option_value(repo: Path, value: str) -> None:
    write_local(repo, f"[easybuild-options]\noptarch = {value}\n")
    with pytest.raises(ConfigError, match="optarch"):
        load_config(repo, ENV)


def test_local_file_overrides_single_keys(repo: Path, tmp_path: Path) -> None:
    base = repo / "eb-kit.ini"
    base.write_text(
        base.read_text() + "\n[easybuild-options]\noptarch = GENERIC\ndebug = 1\n"
    )
    write_local(repo, "[easybuild-options]\noptarch = Intel:xHost\n")
    config = load_config(repo, ENV)
    # One key is replaced; the rest of the section and of the file stays.
    assert config.easybuild_options == {"optarch": "Intel:xHost", "debug": "1"}
    assert config.logdir == Path("/home/alice/eb-dev/logs")


def test_easybuild_option_in_the_wrong_section_gets_a_pointer(repo: Path) -> None:
    write_local(repo, "[easybuild]\nsourcepath-data = /x\n")
    with pytest.raises(ConfigError, match=r"move it to \[easybuild-options\]"):
        load_config(repo, ENV)
    write_local(repo, "[modules]\ndev_prefx = /x\n")
    with pytest.raises(ConfigError) as caught:
        load_config(repo, ENV)
    assert "easybuild-options" not in str(caught.value)
