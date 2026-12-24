"""Tests for preparing a private build directory."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from ebkit.builddir import prepare_build_dir
from ebkit.config import ConfigError


@pytest.fixture
def shared(tmp_path: Path) -> Path:
    """Return a world-writable sticky directory, like /dev/shm or /tmp."""
    path = tmp_path / "shared"
    path.mkdir()
    path.chmod(0o1777)
    return path


def test_creates_missing_directory_private(shared: Path) -> None:
    build = shared / "alice" / "eb-build"
    prepare_build_dir(build)
    assert stat.S_IMODE(build.stat().st_mode) == 0o700
    assert stat.S_IMODE(build.parent.stat().st_mode) == 0o700


def test_accepts_existing_private_directory(shared: Path) -> None:
    build = shared / "alice"
    build.mkdir(mode=0o700)
    prepare_build_dir(build)


@pytest.mark.parametrize("mode", [0o777, 0o770, 0o702])
def test_rejects_directory_writable_by_others(shared: Path, mode: int) -> None:
    build = shared / "alice"
    build.mkdir()
    build.chmod(mode)
    with pytest.raises(ConfigError, match="writable"):
        prepare_build_dir(build)


def test_rejects_symlink_as_build_directory(shared: Path, tmp_path: Path) -> None:
    target = tmp_path / "elsewhere"
    target.mkdir(mode=0o700)
    (shared / "alice").symlink_to(target)
    with pytest.raises(ConfigError, match="symbolic link"):
        prepare_build_dir(shared / "alice")


def test_rejects_symlink_between_shared_dir_and_build_dir(
    shared: Path, tmp_path: Path
) -> None:
    target = tmp_path / "elsewhere"
    target.mkdir(mode=0o700)
    (shared / "alice").symlink_to(target)
    with pytest.raises(ConfigError, match="symbolic link"):
        prepare_build_dir(shared / "alice" / "eb-build")


def test_rejects_directory_of_another_user(
    shared: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build = shared / "alice" / "eb-build"
    build.mkdir(parents=True, mode=0o700)
    monkeypatch.setattr(os, "getuid", lambda: os.stat(build).st_uid + 1)
    with pytest.raises(ConfigError, match="another user"):
        prepare_build_dir(build)


def test_parent_owned_by_another_user_is_fine_outside_shared_dirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A project directory owned by someone else is the user's own choice."""
    build = tmp_path / "project" / "build"
    build.mkdir(parents=True, mode=0o700)
    real_lstat = os.lstat
    uid = os.getuid()

    def fake_lstat(path: os.PathLike[str] | str) -> os.stat_result:
        result = real_lstat(path)
        if Path(path) != build:
            fields = list(result)
            fields[stat.ST_UID] = uid + 1
            return os.stat_result(fields)
        return result

    real_stat = os.stat

    def fake_stat(path: os.PathLike[str] | str) -> os.stat_result:
        """Hide world-writable ancestors of the test's temporary directory."""
        fields = list(real_stat(path))
        fields[stat.ST_MODE] = int(fields[stat.ST_MODE]) & ~stat.S_IWOTH
        return os.stat_result(fields)

    monkeypatch.setattr(os, "lstat", fake_lstat)
    monkeypatch.setattr(os, "stat", fake_stat)
    prepare_build_dir(build)


def test_reports_directory_that_cannot_be_created(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("")
    with pytest.raises(ConfigError, match="cannot create"):
        prepare_build_dir(blocker / "build")


def test_rejects_shared_directory_without_sticky_bit(shared: Path) -> None:
    shared.chmod(0o777)
    with pytest.raises(ConfigError, match="unsafe shared directory"):
        prepare_build_dir(shared / "alice" / "eb-build")


@pytest.mark.parametrize("mode", [0o777, 0o770])
def test_rejects_own_intermediate_directory_writable_by_others(
    shared: Path, mode: int
) -> None:
    middle = shared / "alice"
    middle.mkdir()
    middle.chmod(mode)
    with pytest.raises(ConfigError, match=str(middle)):
        prepare_build_dir(middle / "eb-build")


def test_checks_every_shared_ancestor(shared: Path) -> None:
    inner = shared / "inner"
    inner.mkdir()
    inner.chmod(0o1777)
    shared.chmod(0o777)
    with pytest.raises(ConfigError, match="unsafe shared directory"):
        prepare_build_dir(inner / "alice")


def test_checks_the_physical_path_behind_a_symlinked_ancestor(
    shared: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A link outside shared directories must not hide an unsafe target."""
    real = (shared / "alice").resolve()
    real.mkdir()
    real.chmod(0o770)
    link = tmp_path / "fast"
    link.symlink_to(real)
    outside = set(tmp_path.resolve().parents) | set(tmp_path.parents)
    real_stat = os.stat

    def fake_stat(path: os.PathLike[str] | str) -> os.stat_result:
        """Pretend the temporary directory is not below a shared directory."""
        fields = list(real_stat(path))
        if Path(path) in outside:
            fields[stat.ST_MODE] = int(fields[stat.ST_MODE]) & ~stat.S_IWOTH
        return os.stat_result(fields)

    monkeypatch.setattr(os, "stat", fake_stat)
    with pytest.raises(ConfigError, match=str(real)):
        prepare_build_dir(link / "eb-build")
