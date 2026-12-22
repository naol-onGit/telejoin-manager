"""Database migration runner built on Alembic.

The backend runs migrations synchronously at startup (inside a worker thread).
If a database already exists and is not at the latest revision, a timestamped
backup is created before upgrading.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.paths import get_migrations_dir
from app.services.backup_service import create_database_backup


@dataclass(frozen=True)
class MigrationResult:
    previous_revision: str | None
    current_revision: str | None
    head_revision: str | None
    migrated: bool
    backup_path: Path | None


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


def run_migrations(
    database_path: Path,
    backups_dir: Path,
    *,
    migrations_dir: Path | None = None,
    keep_backups: int = 5,
    now: datetime | None = None,
) -> MigrationResult:
    """Upgrade the database to the latest revision, backing up if needed."""

    database_path = Path(database_path)
    backups_dir = Path(backups_dir)
    database_path.parent.mkdir(parents=True, exist_ok=True)

    config = build_alembic_config(database_path, migrations_dir)
    head_revision = ScriptDirectory.from_config(config).get_current_head()
    previous_revision = get_database_revision(database_path)

    backup_path: Path | None = None
    needs_upgrade = previous_revision != head_revision
    database_exists = database_path.is_file() and database_path.stat().st_size > 0

    if needs_upgrade and database_exists:
        backup_path = create_database_backup(
            database_path,
            backups_dir,
            keep=keep_backups,
            now=now or datetime.now(timezone.utc),
        )

    if needs_upgrade:
        command.upgrade(config, "head")

    current_revision = get_database_revision(database_path)
    return MigrationResult(
        previous_revision=previous_revision,
        current_revision=current_revision,
        head_revision=head_revision,
        migrated=needs_upgrade,
        backup_path=backup_path,
    )
