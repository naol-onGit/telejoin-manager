"""Shared helpers for V2 account-scoped link and queue API tests."""

from __future__ import annotations

import sqlite3
from typing import Any

from app.config import Settings
from app.services.session_crypto import ProtectedKeyStore
from app.services.telegram_storage import CredentialsStore, SessionStore

API_ID = 123456
API_HASH = "0123456789abcdef0123456789abcdef"
NOW = "2026-12-20T00:00:00+00:00"


class StubWorker:
    """Records notifications without contacting Telegram or processing queues."""

    def __init__(self) -> None:
        self.started = False
        self.notifications = 0
        self.shutdown_calls = 0

    def start(self) -> None:
        self.started = True

    def notify(self) -> None:
        self.notifications += 1

    async def shutdown(self) -> None:
        self.shutdown_calls += 1


def db_execute(
    settings: Settings,
    sql: str,
    params: tuple[Any, ...] = (),
) -> None:
    connection = sqlite3.connect(str(settings.database_path), timeout=5)
    try:
        connection.execute(sql, params)
        connection.commit()
    finally:
        connection.close()


def db_query(
    settings: Settings,
    sql: str,
    params: tuple[Any, ...] = (),
) -> list[tuple[Any, ...]]:
    connection = sqlite3.connect(str(settings.database_path), timeout=5)
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()


def seed_account(
    settings: Settings,
    account_id: int = 1,
    username: str | None = None,
    *,
    kind: str = "telegram",
    connected: bool = True,
    removed: bool = False,
    session_string: str | None = None,
) -> str | None:
    """Insert a V2 account row and, when connected, its encrypted session."""

    settings.ensure_directories()
    username = username or f"user{account_id}"
    key_store = ProtectedKeyStore(settings.session_key_path)
    key_store.get_or_create()

    session_file: str | None = None
    if kind == "telegram":
        session_file = (
            "telegram.session.enc"
            if account_id == 1
            else f"account-{account_id}.session.enc"
        )
        usable = connected and not removed
        if usable:
            SessionStore(settings.sessions_dir / session_file, key_store).save(
                session_string or f"SESSION-{account_id}-0123456789abcdef"
            )
            CredentialsStore(settings.telegram_credentials_path, key_store).save(
                API_ID, API_HASH
            )
        is_authorized = 1 if usable else 0
        if removed:
            connection_status = "removed"
        elif connected:
            connection_status = "connected"
        else:
            connection_status = "disconnected"
        telegram_user_id: int | None = 100000 + account_id
        display_name = username.capitalize()
    else:
        is_authorized = 0
        connection_status = "disconnected"
        telegram_user_id = None
        display_name = "Legacy V1 data"

    db_execute(
        settings,
        (
            "INSERT OR REPLACE INTO telegram_account "
            "(id, telegram_user_id, username, display_name, phone_masked, session_file, "
            "is_authorized, account_kind, connection_status, removed_at, connected_at, "
            "last_verified_at, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        ),
        (
            account_id,
            telegram_user_id,
            username if kind == "telegram" else None,
            display_name,
            f"+1***{account_id:02d}" if kind == "telegram" else None,
            session_file,
            is_authorized,
            kind,
            connection_status,
            NOW if removed else None,
            NOW if kind == "telegram" and connected and not removed else None,
            NOW if kind == "telegram" else None,
            NOW,
            NOW,
        ),
    )
    return session_file
