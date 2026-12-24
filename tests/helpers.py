"""Shared helpers for eb-kit tests."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

ENV = {"USER": "alice", "HOME": "/home/alice"}


def write_local(repo: Path, text: str) -> Path:
    """Write the local config file of a test repository."""
    path = repo / "eb-kit.local.ini"
    path.write_text(text)
    return path


def hide_shared_ancestors(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Pretend the temporary directory is not below a world-writable one.

    The location of pytest's temporary directory differs between machines; a
    test that needs a path outside shared directories calls this first.
    """
    outside = set(tmp_path.resolve().parents) | set(tmp_path.parents)
    real_stat = os.stat

    def fake_stat(path: os.PathLike[str] | str) -> os.stat_result:
        fields = list(real_stat(path))
        if Path(path) in outside:
            fields[stat.ST_MODE] = int(fields[stat.ST_MODE]) & ~stat.S_IWOTH
        return os.stat_result(fields)

    monkeypatch.setattr(os, "stat", fake_stat)


def write_note(repo: Path, relpath: str, frontmatter: str, body: str = "") -> Path:
    """Write a note with the given frontmatter lines below a test repository."""
    path = repo / relpath
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{frontmatter.strip()}\n---\n{body}")
    return path
