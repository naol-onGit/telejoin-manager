"""Consistent SQLite backups and backup rotation.

Backups use SQLite's online backup API, which produces a consistent snapshot
even while WAL files exist. Only timestamped ``telejoin-*.db`` files inside the
backups directory are rotated; unrelated files are left alone.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

BACKUP_PREFIX = "telejoin-"
BACKUP_SUFFIX = ".db"


def list_backups(backups_dir: Path) -> list[Path]:
    """Return backup files ordered from oldest to newest."""

    backups_dir = Path(backups_dir)
    if not backups_dir.is_dir():
        return []
    return sorted(
        path
        for path in backups_dir.iterdir()
        if path.is_file()
        and path.name.startswith(BACKUP_PREFIX)
        and path.suffix == BACKUP_SUFFIX
    )


def prune_backups(backups_dir: Path, keep: int) -> list[Path]:
    """Delete the oldest backups beyond ``keep``; return the deleted paths."""

    if keep < 1:
        raise ValueError("keep must be at least 1")

    backups = list_backups(backups_dir)
    stale = backups[:-keep] if len(backups) > keep else []
    deleted: list[Path] = []
    for path in stale:
        path.unlink()
        deleted.append(path)
    return deleted


def create_database_backup(
    database_path: Path,
    backups_dir: Path,
    *,
    keep: int = 5,
    now: datetime | None = None,
) -> Path:
    """Create a timestamped copy of ``database_path`` and rotate old backups."""

    database_path = Path(database_path)
    backups_dir = Path(backups_dir)

    if not database_path.is_file():
        raise FileNotFoundError(f"Database file does not exist: {database_path}")

    backups_dir.mkdir(parents=True, exist_ok=True)

    timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    stamp = timestamp.strftime("%Y%m%d-%H%M%S")
    target = backups_dir / f"{BACKUP_PREFIX}{stamp}{BACKUP_SUFFIX}"
    counter = 2
    while target.exists():
        target = backups_dir / f"{BACKUP_PREFIX}{stamp}-{counter}{BACKUP_SUFFIX}"
        counter += 1

    source: sqlite3.Connection | None = None
    destination: sqlite3.Connection | None = None
    try:
        source = sqlite3.connect(str(database_path), timeout=30)
        destination = sqlite3.connect(str(target))
        source.backup(destination)
        destination.commit()
    except Exception:
        if destination is not None:
            destination.close()
            destination = None
        if source is not None:
            source.close()
            source = None
        target.unlink(missing_ok=True)
        raise
    finally:
        if destination is not None:
            destination.close()
        if source is not None:
            source.close()

    prune_backups(backups_dir, keep)
    return target
