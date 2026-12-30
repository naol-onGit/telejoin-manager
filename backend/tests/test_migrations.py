"""Tests for Alembic migrations and pre-migration backups."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from alembic import command

from app.config import Settings
from app.paths import get_migrations_dir
from app.services.backup_service import list_backups
from app.services.migration_service import (
    build_alembic_config,
    get_database_revision,
    get_head_revision,
    run_migrations,
)

EXPECTED_TABLES = {
    "account_settings",
    "activity_logs",
    "alembic_version",
    "app_settings",
    "collected_links",
    "queue_items",
    "queues",
    "telegram_account",
}


def _table_names(database_path: Path) -> set[str]:
    connection = sqlite3.connect(str(database_path))
    try:
        rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    finally:
        connection.close()
    return {row[0] for row in rows}


def test_head_revision_constant() -> None:
    assert get_head_revision() == "0002_v2_account_ownership"
    assert get_migrations_dir().is_dir()


def test_missing_database_has_no_revision(tmp_path: Path) -> None:
    assert get_database_revision(tmp_path / "absent.db") is None
    assert not (tmp_path / "absent.db").exists()


def test_fresh_database_is_created_and_migrated(make_settings) -> None:
    settings: Settings = make_settings()
    assert not settings.database_path.exists()

    result = run_migrations(settings.database_path, settings.backups_dir, keep_backups=settings.backup_keep)

    assert result.previous_revision is None
    assert result.current_revision == "0002_v2_account_ownership"
    assert result.head_revision == "0002_v2_account_ownership"
    assert result.migrated is True
    assert result.backup_path is None
    assert settings.database_path.is_file()
    assert _table_names(settings.database_path) == EXPECTED_TABLES
    assert list_backups(settings.backups_dir) == []


def test_second_run_is_a_no_op(make_settings) -> None:
    settings: Settings = make_settings()
    first = run_migrations(settings.database_path, settings.backups_dir)
    assert first.backup_path is None

    second = run_migrations(settings.database_path, settings.backups_dir)

    assert second.previous_revision == "0002_v2_account_ownership"
    assert second.current_revision == "0002_v2_account_ownership"
    assert second.migrated is False
    assert second.backup_path is None
    assert list_backups(settings.backups_dir) == []


def test_existing_database_is_backed_up_before_migrating(make_settings) -> None:
    settings: Settings = make_settings()
    settings.database_dir.mkdir(parents=True)

    # Simulate a pre-migration database that already holds user data.
    connection = sqlite3.connect(str(settings.database_path))
    try:
        connection.execute("CREATE TABLE legacy_notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
        connection.execute("INSERT INTO legacy_notes (body) VALUES ('precious data')")
        connection.commit()
    finally:
        connection.close()

    result = run_migrations(settings.database_path, settings.backups_dir, keep_backups=5)

    assert result.migrated is True
    assert result.previous_revision is None
    assert result.backup_path is not None
    assert result.backup_path.parent == settings.backups_dir
    assert result.backup_path.is_file()

    backup = sqlite3.connect(str(result.backup_path))
    try:
        rows = backup.execute("SELECT body FROM legacy_notes").fetchall()
    finally:
        backup.close()
    assert rows == [("precious data",)]

    assert _table_names(settings.database_path) == EXPECTED_TABLES | {"legacy_notes"}


def test_downgrade_and_reupgrade_creates_backup(make_settings) -> None:
    settings: Settings = make_settings()
    run_migrations(settings.database_path, settings.backups_dir)
    assert list_backups(settings.backups_dir) == []

    config = build_alembic_config(settings.database_path)
    command.downgrade(config, "base")

    assert get_database_revision(settings.database_path) is None
    assert _table_names(settings.database_path) == {"alembic_version"}

    result = run_migrations(settings.database_path, settings.backups_dir, keep_backups=5)

    assert result.migrated is True
    assert result.backup_path is not None
    assert result.current_revision == "0002_v2_account_ownership"
    assert _table_names(settings.database_path) == EXPECTED_TABLES
    assert len(list_backups(settings.backups_dir)) == 1


def test_backup_keep_limit_is_respected(make_settings) -> None:
    settings: Settings = make_settings()
    settings.database_dir.mkdir(parents=True)
    connection = sqlite3.connect(str(settings.database_path))
    try:
        connection.execute("CREATE TABLE legacy_notes (id INTEGER PRIMARY KEY, body TEXT)")
        connection.execute("INSERT INTO legacy_notes (body) VALUES ('old data')")
        connection.commit()
    finally:
        connection.close()

    settings.backups_dir.mkdir(parents=True)
    for stamp in ("20260101-000000", "20260102-000000", "20260103-000000"):
        (settings.backups_dir / f"telejoin-{stamp}.db").write_bytes(b"old backup")

    result = run_migrations(settings.database_path, settings.backups_dir, keep_backups=2)

    assert result.backup_path is not None
    backups = list_backups(settings.backups_dir)
    assert len(backups) == 2
    assert backups[-1] == result.backup_path
    assert backups[0].name == "telejoin-20260103-000000.db"
