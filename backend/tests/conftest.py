"""Shared pytest fixtures for the backend test suite."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Callable

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings  # noqa: E402

# Long enough to satisfy validation; used only in tests and never a real secret.
TEST_TOKEN = "test-token-" + "0123456789abcdef" * 4


@pytest.fixture(autouse=True)
def clean_telejoin_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make sure host TELEJOIN_* variables never leak into tests."""

    for key in list(os.environ):
        if key.upper().startswith("TELEJOIN_"):
            monkeypatch.delenv(key, raising=False)


@pytest.fixture
def token() -> str:
    return TEST_TOKEN


@pytest.fixture
def make_settings(tmp_path: Path) -> Callable[..., Settings]:
    def _make(**overrides: Any) -> Settings:
        values: dict[str, Any] = {
            "token": TEST_TOKEN,
            "data_dir": tmp_path / "data",
            "log_level": "DEBUG",
            "backup_keep": 5,
        }
        values.update(overrides)
        return Settings(**values)

    return _make
