"""Shared fixtures for eb-kit tests."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from ebkit.config import BASE_NAME, REPO_ROOT


@pytest.fixture(autouse=True)
def home(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin HOME so that `~` expands the same way everywhere."""
    monkeypatch.setenv("HOME", "/home/alice")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Return a temporary repository root holding the real base config."""
    shutil.copy(REPO_ROOT / BASE_NAME, tmp_path / BASE_NAME)
    return tmp_path
