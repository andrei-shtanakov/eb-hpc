"""Shared helpers for eb-kit tests."""

from __future__ import annotations

from pathlib import Path

ENV = {"USER": "alice", "HOME": "/home/alice"}


def write_local(repo: Path, text: str) -> Path:
    """Write the local config file of a test repository."""
    path = repo / "eb-kit.local.ini"
    path.write_text(text)
    return path
