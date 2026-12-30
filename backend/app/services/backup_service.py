"""Consistent SQLite backups and backup rotation.

Backups use SQLite's online backup API, which produces a consistent snapshot
even while WAL files exist. Only timestamped ``telejoin-*.db`` files inside the
backups directory are rotated; unrelated files are left alone.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

BACKUP_PREFIX = "telejoin-"
BACKUP_SUFFIX = ".db"
PRE_V2_BACKUP_DIR_NAME = "pre-v2"
PRE_V2_MANIFEST_NAME = "manifest.json"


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


def _copy_sqlite_database(source_path: Path, target_path: Path) -> None:
    """Make a consistent SQLite copy using the online backup API."""

    source: sqlite3.Connection | None = None
    destination: sqlite3.Connection | None = None
    try:
        source = sqlite3.connect(str(source_path), timeout=30)
        destination = sqlite3.connect(str(target_path))
        source.backup(destination)
        destination.commit()
    except Exception:
        if destination is not None:
            destination.close()
            destination = None
        if source is not None:
            source.close()
            source = None
        Path(target_path).unlink(missing_ok=True)
        raise
    finally:
        if destination is not None:
            destination.close()
        if source is not None:
            source.close()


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

    _copy_sqlite_database(database_path, target)
    prune_backups(backups_dir, keep)
    return target


def _copy_secret_tree(source_dir: Path, target_dir: Path, folder_name: str) -> list[str]:
    """Copy encrypted files below ``source_dir`` and return relative manifest paths."""

    copied: list[str] = []
    if not source_dir.is_dir():
        return copied
    for root, directories, filenames in os.walk(source_dir):
        directories.sort()
        filenames.sort()
        root_path = Path(root)
        relative_root = root_path.relative_to(source_dir)
        for filename in filenames:
            entry = root_path / filename
            if entry.is_symlink() or not entry.is_file():
                continue
            relative_path = Path(folder_name) / relative_root / filename
            destination = target_dir / relative_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(entry, destination)
            copied.append(relative_path.as_posix())
    return copied


def create_pre_v2_backup(
    database_path: Path,
    config_dir: Path,
    sessions_dir: Path,
    backups_dir: Path,
    *,
    previous_revision: str,
    target_revision: str,
    now: datetime | None = None,
) -> Path:
    """Create a pinned, non-rotating pre-V2 backup bundle.

    The bundle contains a consistent SQLite copy, existing encrypted secret
    files, and a manifest. It lives under ``backups/pre-v2/<timestamp>/`` so
    normal backup rotation never removes it. Secret bytes are copied as-is;
    the manifest contains only file names and revision metadata.
    """

    database_path = Path(database_path)
    config_dir = Path(config_dir)
    sessions_dir = Path(sessions_dir)
    backups_dir = Path(backups_dir)

    if not database_path.is_file():
        raise FileNotFoundError(f"Database file does not exist: {database_path}")

    timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    stamp = timestamp.strftime("%Y%m%d-%H%M%S")
    bundle_root = backups_dir / PRE_V2_BACKUP_DIR_NAME
    bundle_root.mkdir(parents=True, exist_ok=True)
    target_dir = bundle_root / stamp
    counter = 2
    while target_dir.exists():
        target_dir = bundle_root / f"{stamp}-{counter}"
        counter += 1

    target_dir.mkdir(parents=True, exist_ok=False)
    copied_files: list[str] = []
    try:
        _copy_sqlite_database(database_path, target_dir / "telejoin.db")
        for folder_name, source_dir in (
            ("config", config_dir),
            ("sessions", sessions_dir),
        ):
            copied_files.extend(
                _copy_secret_tree(source_dir, target_dir, folder_name)
            )
        manifest = {
            "kind": "pre-v2-backup",
            "created_at": timestamp.isoformat(),
            "previous_revision": previous_revision,
            "target_revision": target_revision,
            "database_backup": "telejoin.db",
            "files": copied_files,
        }
        (target_dir / PRE_V2_MANIFEST_NAME).write_text(
            json.dumps(manifest, indent=2, sort_keys=True),
            encoding="utf-8",
        )
    except Exception:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise
    return target_dir


def list_pre_v2_backups(backups_dir: Path) -> list[Path]:
    """Return pinned pre-V2 backup bundle directories, oldest to newest."""

    root = Path(backups_dir) / PRE_V2_BACKUP_DIR_NAME
    if not root.is_dir():
        return []
    return sorted(
        path for path in root.iterdir() if path.is_dir() and path.name[:1].isdigit()
    )
