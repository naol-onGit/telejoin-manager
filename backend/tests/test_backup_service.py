"""Tests for SQLite backup creation and rotation."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.services.backup_service import (
    create_database_backup,
    list_backups,
    prune_backups,
)


def _create_source_database(path: Path, note: str = "original") -> None:
    connection = sqlite3.connect(str(path))
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
        connection.execute("INSERT INTO notes (body) VALUES (?)", (note,))
        connection.commit()
    finally:
        connection.close()


def test_backup_copies_database_contents(tmp_path: Path) -> None:
    database_path = tmp_path / "database" / "telejoin.db"
    database_path.parent.mkdir(parents=True)
    _create_source_database(database_path, "keep me")
    backups_dir = tmp_path / "backups"

    backup_path = create_database_backup(
        database_path,
        backups_dir,
        now=datetime(2026, 12, 20, 9, 30, 15, tzinfo=timezone.utc),
    )

    assert backup_path == backups_dir / "telejoin-20261220-093015.db"
    assert backup_path.is_file()

    copied = sqlite3.connect(str(backup_path))
    try:
        rows = copied.execute("SELECT body FROM notes").fetchall()
    finally:
        copied.close()
    assert rows == [("keep me",)]

    # Source database remains usable.
    source = sqlite3.connect(str(database_path))
    try:
        assert source.execute("SELECT body FROM notes").fetchall() == [("keep me",)]
    finally:
        source.close()


def test_same_timestamp_creates_unique_backup_name(tmp_path: Path) -> None:
    database_path = tmp_path / "telejoin.db"
    _create_source_database(database_path)
    backups_dir = tmp_path / "backups"
    now = datetime(2026, 12, 20, 9, 30, 15, tzinfo=timezone.utc)

    first = create_database_backup(database_path, backups_dir, keep=5, now=now)
    second = create_database_backup(database_path, backups_dir, keep=5, now=now)

    assert first.name == "telejoin-20261220-093015.db"
    assert second.name == "telejoin-20261220-093015-2.db"
    assert second.is_file()


def test_backup_rotation_keeps_newest_and_ignores_unrelated_files(tmp_path: Path) -> None:
    database_path = tmp_path / "telejoin.db"
    _create_source_database(database_path)
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir()
    unrelated = backups_dir / "notes.txt"
    unrelated.write_text("do not delete", encoding="utf-8")
    fake_other = backups_dir / "other.db"
    fake_other.write_text("not a telejoin backup", encoding="utf-8")

    start = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    created: list[Path] = []
    for index in range(7):
        created.append(
            create_database_backup(
                database_path,
                backups_dir,
                keep=5,
                now=start + timedelta(days=index),
            )
        )

    remaining = list_backups(backups_dir)
    assert remaining == created[-5:]
    assert unrelated.read_text(encoding="utf-8") == "do not delete"
    assert fake_other.exists()


def test_prune_backups_rejects_non_positive_keep(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        prune_backups(tmp_path, 0)


def test_backup_requires_existing_database(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        create_database_backup(tmp_path / "missing.db", tmp_path / "backups")
    assert not (tmp_path / "backups").exists()
