"""Database migration runner built on Alembic.

The backend runs migrations synchronously at startup (inside a worker thread).
If a database already exists and is not at the latest revision, a timestamped
backup is created before upgrading. Upgrading from V1 additionally creates a
pinned pre-V2 bundle containing the database and encrypted secret files.

If an upgrade fails, the failed database copy is preserved for diagnosis and
the pre-migration database backup is restored automatically. The pre-V2
secret files are never modified by this module.
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.paths import get_migrations_dir
from app.services.backup_service import (
    create_database_backup,
    create_pre_v2_backup,
)

logger = logging.getLogger("telejoin.migrations")

V1_REVISION = "0001_initial"


class MigrationFailedError(RuntimeError):
    """Safe migration failure with recovery details for startup logs."""

    def __init__(
        self,
        message: str,
        *,
        restored_from_backup: bool,
        failed_backup: Path | None,
    ) -> None:
        super().__init__(message)
        self.restored_from_backup = restored_from_backup
        self.failed_backup = failed_backup


@dataclass(frozen=True)
class MigrationResult:
    previous_revision: str | None
    current_revision: str | None
    head_revision: str | None
    migrated: bool
    backup_path: Path | None
    pre_v2_backup_dir: Path | None = None
    restored_from_backup: bool = False


def build_sync_database_url(database_path: Path) -> str:
    """Return a synchronous SQLAlchemy URL used only by Alembic."""

    return f"sqlite:///{Path(database_path).resolve().as_posix()}"


def build_alembic_config(database_path: Path, migrations_dir: Path | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", str((migrations_dir or get_migrations_dir()).resolve()))
    config.set_main_option("sqlalchemy.url", build_sync_database_url(database_path))
    return config


def get_head_revision(migrations_dir: Path | None = None) -> str | None:
    config = build_alembic_config(Path("unused.db"), migrations_dir)
    return ScriptDirectory.from_config(config).get_current_head()


def get_database_revision(database_path: Path) -> str | None:
    """Read ``alembic_version`` directly without creating a missing database."""

    database_path = Path(database_path)
    if not database_path.is_file():
        return None

    connection = sqlite3.connect(str(database_path), timeout=30)
    try:
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'alembic_version'"
        ).fetchone()
        if table is None:
            return None
        row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        return str(row[0]) if row and row[0] is not None else None
    finally:
        connection.close()


def _database_sidecars(database_path: Path) -> tuple[Path, Path]:
    return (
        database_path.with_name(database_path.name + "-wal"),
        database_path.with_name(database_path.name + "-shm"),
    )


def _preserve_failed_database(database_path: Path, backups_dir: Path, *, now: datetime) -> Path | None:
    if not database_path.is_file():
        return None
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = now.astimezone(timezone.utc).strftime("%Y%m%d-%H%M%S")
    target = backups_dir / f"failed-telejoin-{stamp}.db"
    counter = 2
    while target.exists():
        target = backups_dir / f"failed-telejoin-{stamp}-{counter}.db"
        counter += 1
    shutil.copy2(database_path, target)
    for suffix, sidecar in (("-wal", _database_sidecars(database_path)[0]), ("-shm", _database_sidecars(database_path)[1])):
        if sidecar.is_file():
            shutil.copy2(sidecar, backups_dir / f"{target.name}{suffix}")
    return target


def _restore_database_backup(backup_path: Path, database_path: Path) -> None:
    wal_path, shm_path = _database_sidecars(database_path)
    for sidecar in (wal_path, shm_path):
        sidecar.unlink(missing_ok=True)
    temporary = database_path.with_name(f".{database_path.name}.restore.tmp")
    try:
        shutil.copy2(backup_path, temporary)
        os.replace(temporary, database_path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _remove_database_files(database_path: Path) -> None:
    wal_path, shm_path = _database_sidecars(database_path)
    for path in (database_path, wal_path, shm_path):
        path.unlink(missing_ok=True)


def _resolve_data_dir(database_path: Path, data_dir: Path | None) -> Path:
    if data_dir is not None:
        return Path(data_dir)
    # Settings layout is <data_dir>/database/telejoin.db.
    if database_path.parent.name == "database":
        return database_path.parent.parent
    return database_path.parent


def run_migrations(
    database_path: Path,
    backups_dir: Path,
    *,
    migrations_dir: Path | None = None,
    keep_backups: int = 5,
    now: datetime | None = None,
    data_dir: Path | None = None,
) -> MigrationResult:
    """Upgrade the database to the latest revision, backing up if needed."""

    database_path = Path(database_path)
    backups_dir = Path(backups_dir)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = now or datetime.now(timezone.utc)

    config = build_alembic_config(database_path, migrations_dir)
    head_revision = ScriptDirectory.from_config(config).get_current_head()
    previous_revision = get_database_revision(database_path)

    backup_path: Path | None = None
    pre_v2_backup_dir: Path | None = None
    restored_from_backup = False
    needs_upgrade = previous_revision != head_revision
    database_exists = database_path.is_file() and database_path.stat().st_size > 0

    if needs_upgrade and database_exists:
        backup_path = create_database_backup(
            database_path,
            backups_dir,
            keep=keep_backups,
            now=timestamp,
        )
        if previous_revision == V1_REVISION:
            resolved_data_dir = _resolve_data_dir(database_path, data_dir)
            pre_v2_backup_dir = create_pre_v2_backup(
                database_path,
                resolved_data_dir / "config",
                resolved_data_dir / "sessions",
                backups_dir,
                previous_revision=previous_revision,
                target_revision=head_revision or "",
                now=timestamp,
            )

    if needs_upgrade:
        try:
            command.upgrade(config, "head")
        except Exception as error:
            failed_backup: Path | None = None
            try:
                failed_backup = _preserve_failed_database(
                    database_path,
                    backups_dir,
                    now=timestamp,
                )
                if backup_path is not None:
                    _restore_database_backup(backup_path, database_path)
                    restored_from_backup = True
                else:
                    _remove_database_files(database_path)
            except Exception as recovery_error:
                logger.error(
                    "Migration failed and automatic recovery failed (%s)",
                    type(recovery_error).__name__,
                )
                raise MigrationFailedError(
                    "Database migration failed and automatic recovery failed. "
                    "Restore the pre-migration backup before retrying.",
                    restored_from_backup=False,
                    failed_backup=failed_backup,
                ) from error
            logger.error(
                "Database migration failed; restored pre-migration backup "
                "(restored_from_backup=%s)",
                restored_from_backup,
            )
            raise MigrationFailedError(
                "Database migration failed. The previous database was restored from the "
                "pre-migration backup.",
                restored_from_backup=restored_from_backup,
                failed_backup=failed_backup,
            ) from error

    current_revision = get_database_revision(database_path)
    return MigrationResult(
        previous_revision=previous_revision,
        current_revision=current_revision,
        head_revision=head_revision,
        migrated=needs_upgrade,
        backup_path=backup_path,
        pre_v2_backup_dir=pre_v2_backup_dir,
        restored_from_backup=restored_from_backup,
    )
