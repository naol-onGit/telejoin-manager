"""Tests for backend configuration loading and validation."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import pytest
from pydantic import ValidationError

from app.config import APP_DIR_NAME, MAX_TOKEN_LENGTH, MIN_TOKEN_LENGTH, Settings, default_data_dir
from tests.conftest import TEST_TOKEN


def test_default_data_dir_uses_localappdata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    result = default_data_dir()

    assert result == (tmp_path / APP_DIR_NAME).resolve()


def test_derived_paths(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()
    data_dir = settings.data_dir

    assert settings.database_dir == data_dir / "database"
    assert settings.database_path == data_dir / "database" / "telejoin.db"
    assert settings.sessions_dir == data_dir / "sessions"
    assert settings.logs_dir == data_dir / "logs"
    assert settings.backups_dir == data_dir / "backups"
    assert settings.config_dir == data_dir / "config"


def test_ensure_directories_creates_layout(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()
    assert not settings.data_dir.exists()

    settings.ensure_directories()

    for directory in (
        settings.data_dir,
        settings.database_dir,
        settings.sessions_dir,
        settings.logs_dir,
        settings.backups_dir,
        settings.config_dir,
    ):
        assert directory.is_dir()

    # Idempotent.
    settings.ensure_directories()


def test_settings_load_from_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("TELEJOIN_TOKEN", TEST_TOKEN)
    monkeypatch.setenv("TELEJOIN_DATA_DIR", str(tmp_path / "env-data"))
    monkeypatch.setenv("TELEJOIN_LOG_LEVEL", " debug ")
    monkeypatch.setenv("TELEJOIN_BACKUP_KEEP", "3")

    settings = Settings()

    assert settings.token.get_secret_value() == TEST_TOKEN
    assert settings.data_dir == (tmp_path / "env-data").resolve()
    assert settings.log_level == "DEBUG"
    assert settings.backup_keep == 3


def test_token_is_required(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("TELEJOIN_DATA_DIR", str(tmp_path / "data"))

    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize(
    "bad_token",
    [
        "short",
        "a" * (MIN_TOKEN_LENGTH - 1),
        "a" * (MAX_TOKEN_LENGTH + 1),
        "valid-length-token-with spaces inside-0123456789abcdef",
    ],
)
def test_invalid_tokens_are_rejected(bad_token: str, tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        Settings(token=bad_token, data_dir=tmp_path / "data")


def test_valid_token_boundaries(tmp_path: Path) -> None:
    minimum = Settings(token="a" * MIN_TOKEN_LENGTH, data_dir=tmp_path / "a")
    maximum = Settings(token="b" * MAX_TOKEN_LENGTH, data_dir=tmp_path / "b")

    assert minimum.token.get_secret_value() == "a" * MIN_TOKEN_LENGTH
    assert maximum.token.get_secret_value() == "b" * MAX_TOKEN_LENGTH


def test_token_is_masked_in_representations(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()

    assert TEST_TOKEN not in repr(settings)
    assert TEST_TOKEN not in str(settings)
    assert TEST_TOKEN not in repr(settings.token)


@pytest.mark.parametrize("bad_keep", [0, -1, 51])
def test_backup_keep_bounds(bad_keep: int, tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        Settings(token=TEST_TOKEN, data_dir=tmp_path / "data", backup_keep=bad_keep)
