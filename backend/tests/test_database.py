"""Tests for SQLite engine settings and ORM constraints."""

from __future__ import annotations

from typing import Callable

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.config import Settings
from app.database import (
    check_database_connection,
    checkpoint_database,
    create_database_engine,
    create_session_factory,
)
from app.models import ActivityLog, AppSetting, Queue, QueueItem, TelegramAccount
from app.services.migration_service import run_migrations


@pytest.fixture
def migrated_settings(make_settings: Callable[..., Settings]) -> Settings:
    settings = make_settings()
    run_migrations(settings.database_path, settings.backups_dir)
    return settings


def _public_item(queue_id: int, fingerprint: str, username: str = "example") -> QueueItem:
    return QueueItem(
        queue_id=queue_id,
        position=0,
        link_type="public_username",
        normalized_url=f"https://t.me/{username}",
        public_username=username,
        fingerprint=fingerprint,
    )


def _private_item(queue_id: int, fingerprint: str) -> QueueItem:
    return QueueItem(
        queue_id=queue_id,
        position=1,
        link_type="private_invite",
        invite_url_encrypted="encrypted-placeholder",
        fingerprint=fingerprint,
    )


async def test_sqlite_pragmas_are_applied(migrated_settings: Settings) -> None:
    engine = create_database_engine(migrated_settings.database_path)
    try:
        async with engine.connect() as connection:
            foreign_keys = (await connection.execute(text("PRAGMA foreign_keys"))).scalar_one()
            busy_timeout = (await connection.execute(text("PRAGMA busy_timeout"))).scalar_one()
            journal_mode = (await connection.execute(text("PRAGMA journal_mode"))).scalar_one()

        assert foreign_keys == 1
        assert busy_timeout == 5000
        assert str(journal_mode).lower() == "wal"
        assert await check_database_connection(engine) is True
    finally:
        await engine.dispose()


async def test_shutdown_checkpoint_truncates_wal(make_settings) -> None:
    settings = make_settings()
    run_migrations(settings.database_path, settings.backups_dir)
    engine = create_database_engine(settings.database_path)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            queue = Queue(name="Checkpoint queue")
            session.add(queue)
            await session.commit()
        await engine.dispose()
        engine = create_database_engine(settings.database_path)
        await checkpoint_database(engine)
        wal_path = settings.database_path.with_name(settings.database_path.name + "-wal")
        assert not wal_path.exists() or wal_path.stat().st_size == 0
    finally:
        await engine.dispose()


async def test_health_check_returns_false_when_database_cannot_be_opened(tmp_path) -> None:
    # Point the engine at a directory instead of a file so SQLite cannot open it.
    unusable_path = tmp_path / "not-a-database"
    unusable_path.mkdir()
    engine = create_database_engine(unusable_path)
    try:
        assert await check_database_connection(engine) is False
    finally:
        await engine.dispose()


async def test_queue_and_items_round_trip_with_defaults(migrated_settings: Settings) -> None:
    engine = create_database_engine(migrated_settings.database_path)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            queue = Queue(name="Morning batch")
            session.add(queue)
            await session.flush()

            public_item = _public_item(queue.id, "a" * 64)
            private_item = _private_item(queue.id, "b" * 64)
            session.add_all([public_item, private_item])
            session.add(ActivityLog(event_type="queue.created", queue_id=queue.id, message="Queue created"))
            session.add(AppSetting(key="theme", value_json='"system"'))
            await session.commit()
            queue_id = queue.id
            public_id = public_item.id

        async with factory() as session:
            queue = await session.get(Queue, queue_id)
            assert queue is not None
            assert queue.status == "idle"
            assert queue.created_at is not None
            assert queue.updated_at is not None

            items = (
                await session.execute(
                    select(QueueItem).where(QueueItem.queue_id == queue_id).order_by(QueueItem.position)
                )
            ).scalars().all()
            assert [item.link_type for item in items] == ["public_username", "private_invite"]
            assert all(item.status == "pending" for item in items)
            assert all(item.attempt_count == 0 for item in items)
            assert all(item.retry_at is None for item in items)
            assert items[0].public_username == "example"
            assert items[0].invite_url_encrypted is None
            assert items[1].invite_url_encrypted == "encrypted-placeholder"
            assert items[1].public_username is None

            setting = await session.get(AppSetting, "theme")
            assert setting is not None and setting.value_json == '"system"'

        async with factory() as session:
            queue = await session.get(Queue, queue_id)
            assert queue is not None
            await session.delete(queue)
            await session.commit()

        async with factory() as session:
            remaining = (
                await session.execute(
                    select(func.count()).select_from(QueueItem).where(QueueItem.queue_id == queue_id)
                )
            ).scalar_one()
            assert remaining == 0
    finally:
        await engine.dispose()


async def test_invalid_queue_status_is_rejected(migrated_settings: Settings) -> None:
    engine = create_database_engine(migrated_settings.database_path)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            session.add(Queue(name="Bad", status="bogus"))
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()
    finally:
        await engine.dispose()


async def test_invalid_item_status_is_rejected(migrated_settings: Settings) -> None:
    engine = create_database_engine(migrated_settings.database_path)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            queue = Queue(name="Bad item")
            session.add(queue)
            await session.flush()
            item = _public_item(queue.id, "c" * 64)
            item.status = "bogus"
            session.add(item)
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    "overrides",
    [
        # Public link with a username missing.
        {"link_type": "public_username", "public_username": None},
        # Private link without encrypted payload.
        {"link_type": "private_invite", "invite_url_encrypted": None},
        # Public link carrying a private invite payload.
        {
            "link_type": "public_username",
            "invite_url_encrypted": "should-not-be-here",
        },
        # Unknown link type.
        {"link_type": "unknown"},
    ],
)
async def test_link_payload_constraints(
    migrated_settings: Settings, overrides: dict[str, object]
) -> None:
    engine = create_database_engine(migrated_settings.database_path)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            queue = Queue(name="Payload check")
            session.add(queue)
            await session.flush()
            values: dict[str, object] = {
                "queue_id": queue.id,
                "position": 0,
                "link_type": "public_username",
                "public_username": "example",
                "fingerprint": "d" * 64,
            }
            values.update(overrides)
            session.add(QueueItem(**values))
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()
    finally:
        await engine.dispose()


async def test_fingerprint_is_unique_per_queue(migrated_settings: Settings) -> None:
    engine = create_database_engine(migrated_settings.database_path)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            first = Queue(name="First")
            second = Queue(name="Second")
            session.add_all([first, second])
            await session.flush()

            session.add(_public_item(first.id, "e" * 64, "alpha"))
            session.add(_public_item(second.id, "e" * 64, "alpha"))
            await session.commit()

            session.add(_public_item(first.id, "e" * 64, "beta"))
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()
    finally:
        await engine.dispose()


async def test_foreign_key_rejects_unknown_queue(migrated_settings: Settings) -> None:
    engine = create_database_engine(migrated_settings.database_path)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            session.add(_public_item(9999, "f" * 64))
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()
    finally:
        await engine.dispose()


async def test_only_one_telegram_account_row_is_allowed(migrated_settings: Settings) -> None:
    engine = create_database_engine(migrated_settings.database_path)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            session.add(TelegramAccount(id=1, username="first", is_authorized=False))
            await session.commit()

            with pytest.raises(IntegrityError):
                await session.execute(
                    text(
                        "INSERT INTO telegram_account "
                        "(id, is_authorized, created_at, updated_at) "
                        "VALUES (2, 0, '2026-01-01', '2026-01-01')"
                    )
                )
                await session.commit()
            await session.rollback()
    finally:
        await engine.dispose()
