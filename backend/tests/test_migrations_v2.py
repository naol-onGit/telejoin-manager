"""Tests for the V1 -> V2 account ownership migration and recovery."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command

from app.config import Settings
from app.services.backup_service import (
    create_database_backup,
    list_backups,
    list_pre_v2_backups,
)
from app.services.migration_service import (
    MigrationFailedError,
    build_alembic_config,
    get_database_revision,
    run_migrations,
)

FIXED_NOW = datetime(2026, 12, 27, 9, 30, 15, tzinfo=timezone.utc)
SECRET_FILES = {
    "config/session.key": b"wrapped-session-key",
    "config/telegram_credentials.enc": b"encrypted-api-credentials",
    "sessions/telegram.session.enc": b"encrypted-telegram-session",
    "sessions/nested/future-session.enc": b"nested-encrypted-secret",
}


def _create_v1_database(settings: Settings) -> None:
    settings.database_dir.mkdir(parents=True, exist_ok=True)
    config = build_alembic_config(settings.database_path)
    command.upgrade(config, "0001_initial")
    assert get_database_revision(settings.database_path) == "0001_initial"


def _seed_secret_files(settings: Settings) -> None:
    for relative, data in SECRET_FILES.items():
        path = settings.data_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def _insert_v1_data(connection: sqlite3.Connection, *, with_account: bool) -> None:
    if with_account:
        connection.execute(
            "INSERT INTO telegram_account ("
            "id, telegram_user_id, username, display_name, phone_masked, session_file, "
            "is_authorized, connected_at, last_verified_at, created_at, updated_at"
            ") VALUES ("
            "1, 1001, 'alice', 'Alice Example', '+1***23', 'telegram.session.enc', "
            "1, '2026-12-20 10:00:00', '2026-12-21 10:00:00', "
            "'2026-12-20 09:00:00', '2026-12-21 10:00:00')"
        )
    connection.execute(
        "INSERT INTO queues ("
        "id, name, status, created_at, updated_at, started_at, paused_at, stopped_at, completed_at"
        ") VALUES ("
        "1, 'Join queue', 'stopped', '2026-12-20 09:00:00', '2026-12-21 10:00:00', "
        "'2026-12-20 09:10:00', NULL, '2026-12-21 10:00:00', NULL)"
    )
    queue_items = [
        (
            1,
            1,
            1,
            "public_username",
            "https://t.me/alpha",
            "alpha",
            None,
            "a" * 64,
            111,
            "alpha",
            "Alpha Group",
            "joined",
            None,
            None,
            None,
            1,
            "2026-12-20 09:01:00",
            "2026-12-20 09:20:00",
            "2026-12-20 09:20:00",
        ),
        (
            2,
            1,
            2,
            "private_invite",
            None,
            None,
            "ciphertext-private-invite",
            "b" * 64,
            None,
            None,
            "Secret Group",
            "expired",
            "invite_expired",
            "This invitation link has expired or was revoked.",
            None,
            1,
            "2026-12-20 09:02:00",
            "2026-12-20 09:30:00",
            "2026-12-20 09:30:00",
        ),
        (
            3,
            1,
            3,
            "public_username",
            "https://t.me/beta",
            "beta",
            None,
            "c" * 64,
            None,
            "beta",
            "Beta Group",
            "approval_required",
            "approval_required",
            "Join request sent. An administrator must approve it.",
            None,
            1,
            "2026-12-20 09:03:00",
            "2026-12-20 09:40:00",
            "2026-12-20 09:40:00",
        ),
        (
            4,
            1,
            4,
            "public_username",
            "https://t.me/gamma",
            "gamma",
            None,
            "d" * 64,
            None,
            None,
            None,
            "processing",
            None,
            None,
            None,
            1,
            "2026-12-20 09:04:00",
            "2026-12-20 09:50:00",
            None,
        ),
    ]
    connection.executemany(
        "INSERT INTO queue_items ("
        "id, queue_id, position, link_type, normalized_url, public_username, "
        "invite_url_encrypted, fingerprint, community_id, community_username, "
        "community_title, status, error_code, error_message, retry_at, attempt_count, "
        "created_at, updated_at, processed_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        queue_items,
    )
    connection.executemany(
        "INSERT INTO activity_logs ("
        "id, event_type, queue_id, queue_item_id, message, details_json, created_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (
                1,
                "queue_started",
                1,
                None,
                "Queue started with 4 pending link(s).",
                '{"pending": 4}',
                "2026-12-20 09:10:00",
            ),
            (
                2,
                "item_joined",
                1,
                1,
                "Joined t.me/alpha.",
                '{"item_id": 1, "status": "joined"}',
                "2026-12-20 09:20:00",
            ),
        ],
    )


def _seed_v1_database(
    settings: Settings,
    *,
    with_account: bool,
    with_data: bool,
    with_secrets: bool = True,
) -> None:
    _create_v1_database(settings)
    connection = sqlite3.connect(str(settings.database_path))
    try:
        if with_data:
            _insert_v1_data(connection, with_account=with_account)
        elif with_account:
            connection.execute(
                "INSERT INTO telegram_account ("
                "id, telegram_user_id, username, display_name, phone_masked, session_file, "
                "is_authorized, connected_at, last_verified_at, created_at, updated_at"
                ") VALUES ("
                "1, 1001, 'alice', 'Alice Example', '+1***23', 'telegram.session.enc', "
                "0, NULL, NULL, '2026-12-20 09:00:00', '2026-12-20 09:00:00')"
            )
        connection.commit()
    finally:
        connection.close()
    if with_secrets:
        _seed_secret_files(settings)


def _read_rows(settings: Settings, sql: str, params: tuple[object, ...] = ()) -> list[tuple]:
    connection = sqlite3.connect(str(settings.database_path))
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()


def test_v1_upgrade_with_account_backfills_ownership_and_pins_backup(make_settings) -> None:
    settings: Settings = make_settings()
    _seed_v1_database(settings, with_account=True, with_data=True)

    result = run_migrations(
        settings.database_path,
        settings.backups_dir,
        keep_backups=2,
        now=FIXED_NOW,
        data_dir=settings.data_dir,
    )

    assert result.previous_revision == "0001_initial"
    assert result.current_revision == "0002_v2_account_ownership"
    assert result.head_revision == "0002_v2_account_ownership"
    assert result.migrated is True
    assert result.restored_from_backup is False
    assert result.backup_path == settings.backups_dir / "telejoin-20261227-093015.db"
    assert result.backup_path.is_file()
    assert result.pre_v2_backup_dir == (
        settings.backups_dir / "pre-v2" / "20261227-093015"
    )
    assert result.pre_v2_backup_dir is not None
    assert result.pre_v2_backup_dir.is_dir()

    # The normal backup is still a readable V1 database.
    backup_connection = sqlite3.connect(str(result.backup_path))
    try:
        assert backup_connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchall() == [("0001_initial",)]
        assert backup_connection.execute(
            "SELECT COUNT(*) FROM queue_items"
        ).fetchone() == (4,)
    finally:
        backup_connection.close()

    # The pinned pre-V2 bundle contains the DB, encrypted secret files, and manifest.
    bundle_db = result.pre_v2_backup_dir / "telejoin.db"
    assert bundle_db.is_file()
    bundle_connection = sqlite3.connect(str(bundle_db))
    try:
        assert bundle_connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchall() == [("0001_initial",)]
        assert bundle_connection.execute(
            "SELECT COUNT(*) FROM activity_logs"
        ).fetchone() == (2,)
    finally:
        bundle_connection.close()
    for relative, data in SECRET_FILES.items():
        assert (result.pre_v2_backup_dir / relative).read_bytes() == data
    manifest = json.loads(
        (result.pre_v2_backup_dir / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["kind"] == "pre-v2-backup"
    assert manifest["previous_revision"] == "0001_initial"
    assert manifest["target_revision"] == "0002_v2_account_ownership"
    assert manifest["database_backup"] == "telejoin.db"
    assert sorted(manifest["files"]) == sorted(SECRET_FILES)
    assert settings.sessions_dir.joinpath("telegram.session.enc").read_bytes() == (
        SECRET_FILES["sessions/telegram.session.enc"]
    )

    # Account row preserved and enriched.
    accounts = _read_rows(
        settings,
        "SELECT id, telegram_user_id, username, display_name, phone_masked, "
        "session_file, is_authorized, account_kind, connection_status, removed_at "
        "FROM telegram_account",
    )
    assert accounts == [
        (
            1,
            1001,
            "alice",
            "Alice Example",
            "+1***23",
            "telegram.session.enc",
            1,
            "telegram",
            "connected",
            None,
        )
    ]

    # Queue and activity history are attributed to the account.
    assert _read_rows(settings, "SELECT id, account_id, status FROM queues") == [
        (1, 1, "stopped")
    ]
    logs = _read_rows(
        settings,
        "SELECT id, account_id, event_type, message, details_json FROM activity_logs "
        "ORDER BY id",
    )
    assert logs == [
        (1, 1, "queue_started", "Queue started with 4 pending link(s).", '{"pending": 4}'),
        (
            2,
            1,
            "item_joined",
            "Joined t.me/alpha.",
            '{"item_id": 1, "status": "joined"}',
        ),
    ]

    # Collected links are created with mapped statuses and preserved payloads.
    links = _read_rows(
        settings,
        "SELECT account_id, link_type, fingerprint, original_url, normalized_url, "
        "public_username, invite_url_encrypted, community_name, access_requirement, "
        "status, validation_evidence_code, validation_evidence_message "
        "FROM collected_links ORDER BY id",
    )
    assert len(links) == 4
    assert links[0] == (
        1,
        "public_username",
        "a" * 64,
        "https://t.me/alpha",
        "https://t.me/alpha",
        "alpha",
        None,
        "Alpha Group",
        "unknown",
        "joined",
        None,
        None,
    )
    assert links[1] == (
        1,
        "private_invite",
        "b" * 64,
        None,
        None,
        None,
        "ciphertext-private-invite",
        "Secret Group",
        "unknown",
        "expired",
        "invite_expired",
        "This invitation link has expired or was revoked.",
    )
    assert links[2] == (
        1,
        "public_username",
        "c" * 64,
        "https://t.me/beta",
        "https://t.me/beta",
        "beta",
        None,
        "Beta Group",
        "approval_required",
        "approval_pending",
        "approval_required",
        "Join request sent. An administrator must approve it.",
    )
    assert links[3] == (
        1,
        "public_username",
        "d" * 64,
        "https://t.me/gamma",
        "https://t.me/gamma",
        "gamma",
        None,
        None,
        "unknown",
        "pending_validation",
        None,
        None,
    )

    # Queue item snapshots and V1 statuses remain intact and link to collected links.
    items = _read_rows(
        settings,
        "SELECT id, status, link_type, normalized_url, invite_url_encrypted, "
        "collected_link_id, batch_number, batch_position FROM queue_items ORDER BY id",
    )
    assert items == [
        (1, "joined", "public_username", "https://t.me/alpha", None, 1, None, None),
        (
            2,
            "expired",
            "private_invite",
            None,
            "ciphertext-private-invite",
            2,
            None,
            None,
        ),
        (3, "approval_required", "public_username", "https://t.me/beta", None, 3, None, None),
        (4, "processing", "public_username", "https://t.me/gamma", None, 4, None, None),
    ]
    assert _read_rows(settings, "PRAGMA foreign_key_check") == []

    # Re-running is a no-op and creates no additional backups or bundles.
    second = run_migrations(
        settings.database_path,
        settings.backups_dir,
        keep_backups=2,
        now=FIXED_NOW,
        data_dir=settings.data_dir,
    )
    assert second.migrated is False
    assert second.backup_path is None
    assert second.pre_v2_backup_dir is None
    assert len(list_pre_v2_backups(settings.backups_dir)) == 1
    assert _read_rows(settings, "SELECT COUNT(*) FROM telegram_account") == [(1,)]


def test_v1_upgrade_without_account_creates_legacy_owner(make_settings) -> None:
    settings: Settings = make_settings()
    _seed_v1_database(settings, with_account=False, with_data=True)

    result = run_migrations(
        settings.database_path,
        settings.backups_dir,
        now=FIXED_NOW,
        data_dir=settings.data_dir,
    )

    assert result.pre_v2_backup_dir is not None
    accounts = _read_rows(
        settings,
        "SELECT id, telegram_user_id, display_name, session_file, is_authorized, "
        "account_kind, connection_status, removed_at FROM telegram_account",
    )
    assert len(accounts) == 1
    account_id, user_id, display_name, session_file, authorized, kind, status, removed = accounts[0]
    assert user_id is None
    assert display_name == "Legacy V1 data"
    assert session_file is None
    assert authorized == 0
    assert kind == "legacy_v1"
    assert status == "disconnected"
    assert removed is None

    assert _read_rows(settings, "SELECT account_id FROM queues") == [(account_id,)]
    assert _read_rows(
        settings, "SELECT DISTINCT account_id FROM activity_logs"
    ) == [(account_id,)]
    assert _read_rows(
        settings, "SELECT DISTINCT account_id FROM collected_links"
    ) == [(account_id,)]
    assert _read_rows(settings, "SELECT COUNT(*) FROM queue_items WHERE collected_link_id IS NULL") == [
        (0,)
    ]
    assert _read_rows(settings, "SELECT COUNT(*) FROM queue_items") == [(4,)]
    assert _read_rows(settings, "SELECT COUNT(*) FROM activity_logs") == [(2,)]
    assert _read_rows(settings, "PRAGMA foreign_key_check") == []


def test_v1_duplicate_fingerprints_share_one_collected_link(make_settings) -> None:
    settings: Settings = make_settings()
    _create_v1_database(settings)
    connection = sqlite3.connect(str(settings.database_path))
    try:
        connection.execute(
            "INSERT INTO telegram_account ("
            "id, telegram_user_id, username, display_name, phone_masked, session_file, "
            "is_authorized, connected_at, last_verified_at, created_at, updated_at"
            ") VALUES (1, 77, 'owner', 'Owner', NULL, 'telegram.session.enc', "
            "1, NULL, NULL, '2026-12-20 09:00:00', '2026-12-20 09:00:00')"
        )
        for queue_id in (1, 2):
            connection.execute(
                "INSERT INTO queues ("
                "id, name, status, created_at, updated_at"
                ") VALUES (?, ?, 'idle', '2026-12-20 09:00:00', '2026-12-20 09:00:00')",
                (queue_id, f"Queue {queue_id}"),
            )
            connection.execute(
                "INSERT INTO queue_items ("
                "id, queue_id, position, link_type, normalized_url, public_username, "
                "invite_url_encrypted, fingerprint, status, attempt_count, created_at, updated_at"
                ") VALUES (?, ?, 0, 'public_username', 'https://t.me/shared', 'shared', "
                "NULL, ?, 'pending', 0, '2026-12-20 09:01:00', '2026-12-20 09:01:00')",
                (queue_id, queue_id, "e" * 64),
            )
        connection.commit()
    finally:
        connection.close()

    run_migrations(
        settings.database_path,
        settings.backups_dir,
        now=FIXED_NOW,
        data_dir=settings.data_dir,
    )

    assert _read_rows(
        settings,
        "SELECT id, account_id, status FROM collected_links",
    ) == [(1, 1, "pending_validation")]
    links = _read_rows(
        settings,
        "SELECT id, queue_id, collected_link_id FROM queue_items ORDER BY id",
    )
    assert links == [(1, 1, 1), (2, 2, 1)]


def test_downgrade_v2_to_v1_preserves_single_account_data(make_settings) -> None:
    settings: Settings = make_settings()
    _seed_v1_database(settings, with_account=True, with_data=True)
    run_migrations(
        settings.database_path,
        settings.backups_dir,
        now=FIXED_NOW,
        data_dir=settings.data_dir,
    )

    command.downgrade(build_alembic_config(settings.database_path), "0001_initial")

    assert get_database_revision(settings.database_path) == "0001_initial"
    tables = {
        row[0]
        for row in _read_rows(
            settings,
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'",
        )
    }
    assert tables == {
        "activity_logs",
        "alembic_version",
        "app_settings",
        "queue_items",
        "queues",
        "telegram_account",
    }
    assert _read_rows(
        settings,
        "SELECT id, username, is_authorized FROM telegram_account",
    ) == [(1, "alice", 1)]
    assert _read_rows(settings, "SELECT COUNT(*) FROM queues") == [(1,)]
    assert _read_rows(settings, "SELECT COUNT(*) FROM queue_items") == [(4,)]
    assert _read_rows(settings, "SELECT COUNT(*) FROM activity_logs") == [(2,)]
    assert _read_rows(settings, "PRAGMA foreign_key_check") == []


def test_downgrade_refuses_legacy_owner_or_multiple_accounts(make_settings) -> None:
    settings: Settings = make_settings()
    _seed_v1_database(settings, with_account=False, with_data=True)
    run_migrations(
        settings.database_path,
        settings.backups_dir,
        now=FIXED_NOW,
        data_dir=settings.data_dir,
    )

    with pytest.raises(RuntimeError, match="Cannot downgrade"):
        command.downgrade(build_alembic_config(settings.database_path), "0001_initial")

    assert get_database_revision(settings.database_path) == "0002_v2_account_ownership"
    assert _read_rows(
        settings,
        "SELECT id, account_kind FROM telegram_account",
    ) == [(1, "legacy_v1")]
    assert _read_rows(settings, "SELECT COUNT(*) FROM queue_items") == [(4,)]


def test_v1_upgrade_with_no_data_creates_no_legacy_account(make_settings) -> None:
    settings: Settings = make_settings()
    _create_v1_database(settings)
    connection = sqlite3.connect(str(settings.database_path))
    try:
        connection.execute(
            "INSERT INTO app_settings (key, value_json, updated_at) "
            "VALUES ('app_preferences', '{\"theme\":\"dark\"}', '2026-12-20 09:00:00')"
        )
        connection.commit()
    finally:
        connection.close()

    result = run_migrations(
        settings.database_path,
        settings.backups_dir,
        now=FIXED_NOW,
        data_dir=settings.data_dir,
    )

    assert result.pre_v2_backup_dir is not None
    assert _read_rows(settings, "SELECT COUNT(*) FROM telegram_account") == [(0,)]
    assert _read_rows(settings, "SELECT COUNT(*) FROM collected_links") == [(0,)]
    assert _read_rows(settings, "SELECT COUNT(*) FROM queues") == [(0,)]
    assert _read_rows(
        settings, "SELECT key, value_json FROM app_settings"
    ) == [("app_preferences", '{"theme":"dark"}')]


def test_failed_v1_migration_restores_database_and_keeps_diagnostics(
    make_settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings: Settings = make_settings()
    _seed_v1_database(settings, with_account=True, with_data=True)

    from app.services import migration_service

    real_upgrade = migration_service.command.upgrade

    def failing_upgrade(*args, **kwargs) -> None:
        # Simulate a failure after Alembic has already modified the database so
        # recovery is tested against a real partially migrated file.
        real_upgrade(*args, **kwargs)
        raise RuntimeError("simulated migration failure after schema changes")

    monkeypatch.setattr("app.services.migration_service.command.upgrade", failing_upgrade)

    with pytest.raises(MigrationFailedError) as excinfo:
        run_migrations(
            settings.database_path,
            settings.backups_dir,
            keep_backups=2,
            now=FIXED_NOW,
            data_dir=settings.data_dir,
        )

    error = excinfo.value
    assert error.restored_from_backup is True
    assert error.failed_backup is not None
    assert error.failed_backup.is_file()
    assert error.failed_backup.name.startswith("failed-telejoin-")
    assert get_database_revision(error.failed_backup) == "0002_v2_account_ownership"

    # Database restored to the V1 revision with all original data intact.
    assert get_database_revision(settings.database_path) == "0001_initial"
    failed_connection = sqlite3.connect(str(error.failed_backup))
    try:
        assert failed_connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchall() == [("0002_v2_account_ownership",)]
        assert failed_connection.execute(
            "SELECT COUNT(*) FROM collected_links"
        ).fetchone() == (4,)
    finally:
        failed_connection.close()
    tables = {
        row[0]
        for row in _read_rows(
            settings,
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'",
        )
    }
    assert "collected_links" not in tables
    assert "account_settings" not in tables
    assert _read_rows(settings, "SELECT COUNT(*) FROM telegram_account") == [(1,)]
    assert _read_rows(settings, "SELECT COUNT(*) FROM queue_items") == [(4,)]
    assert _read_rows(settings, "SELECT COUNT(*) FROM activity_logs") == [(2,)]

    # Normal backup and pinned pre-V2 bundle remain available for recovery.
    backups = list_backups(settings.backups_dir)
    assert len(backups) == 1
    assert backups[0].name == "telejoin-20261227-093015.db"
    bundles = list_pre_v2_backups(settings.backups_dir)
    assert len(bundles) == 1
    assert (bundles[0] / "telejoin.db").is_file()
    for relative, data in SECRET_FILES.items():
        assert (bundles[0] / relative).read_bytes() == data
        assert (settings.data_dir / relative).read_bytes() == data


def test_pinned_pre_v2_bundle_survives_regular_backup_rotation(make_settings) -> None:
    settings: Settings = make_settings()
    _seed_v1_database(settings, with_account=True, with_data=True)
    result = run_migrations(
        settings.database_path,
        settings.backups_dir,
        keep_backups=1,
        now=FIXED_NOW,
        data_dir=settings.data_dir,
    )
    bundle = result.pre_v2_backup_dir
    assert bundle is not None

    for day in range(1, 6):
        create_database_backup(
            settings.database_path,
            settings.backups_dir,
            keep=1,
            now=datetime(2027, 1, day, tzinfo=timezone.utc),
        )

    assert len(list_backups(settings.backups_dir)) == 1
    assert bundle.is_dir()
    assert (bundle / "telejoin.db").is_file()
    assert (bundle / "manifest.json").is_file()
    for relative, data in SECRET_FILES.items():
        assert (bundle / relative).read_bytes() == data
