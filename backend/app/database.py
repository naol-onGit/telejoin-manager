"""Async SQLite engine and session helpers.

SQLite runs in WAL mode with foreign keys enabled and a busy timeout so the
single backend process can read and write safely. Only the backend opens the
database; no other process accesses it.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

BUSY_TIMEOUT_MS = 5000


def build_async_database_url(database_path: Path) -> str:
    """Return a SQLAlchemy aiosqlite URL for an absolute filesystem path."""

    return f"sqlite+aiosqlite:///{Path(database_path).resolve().as_posix()}"


def _apply_sqlite_pragmas(dbapi_connection: object, _connection_record: object) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
    finally:
        cursor.close()


def create_database_engine(database_path: Path) -> AsyncEngine:
    """Create an async engine with TeleJoin Manager's SQLite settings."""

    database_path = Path(database_path)
    database_path.parent.mkdir(parents=True, exist_ok=True)

    engine = create_async_engine(
        build_async_database_url(database_path),
        echo=False,
        pool_pre_ping=False,
    )
    event.listen(engine.sync_engine, "connect", _apply_sqlite_pragmas)
    return engine


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create the session factory used by API dependencies and services."""

    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


async def check_database_connection(engine: AsyncEngine) -> bool:
    """Return True when a trivial query against the database succeeds."""

    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


async def checkpoint_database(engine: AsyncEngine) -> None:
    """Flush the SQLite WAL into the main database during graceful shutdown."""

    async with engine.connect() as connection:
        autocommit = await connection.execution_options(isolation_level="AUTOCOMMIT")
        await autocommit.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
