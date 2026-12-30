"""V2 account ownership and collected links foundation.

Revision ID: 0002_v2_account_ownership
Revises: 0001_initial
Create Date: 2026-12-27

Changes:
  * Evolve ``telegram_account`` from a single-row table into multi-account
    records with account kind, connection status, and soft-removal metadata.
  * Add per-account ``account_settings`` and ``collected_links`` tables.
  * Attribute queues, queue items, and activity logs to an account.
  * Backfill V1 rows. If V1 has an account row it owns all legacy data. If V1
    has data but no account row, a hidden ``legacy_v1`` account is created so
    no history is lost or mixed into future Telegram accounts.
  * Preserve V1 queue/history rows and link payloads unchanged.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0002_v2_account_ownership"
down_revision: str | None = "0001_initial"
branch_labels = None
depends_on = None

ACCOUNT_KINDS = ("telegram", "legacy_v1")
CONNECTION_STATUSES = ("connected", "disconnected", "attention", "removed")
QUEUE_STATUSES = ("idle", "running", "paused", "stopped", "completed")
ITEM_STATUSES = (
    "pending",
    "processing",
    "joined",
    "already_joined",
    "approval_required",
    "invalid",
    "expired",
    "failed",
    "rate_limited",
)
LINK_TYPES = ("public_username", "private_invite")
ACCESS_REQUIREMENTS = ("direct", "approval_required", "unknown")
COLLECTED_LINK_STATUSES = (
    "pending_validation",
    "active",
    "expired",
    "invalid",
    "joined",
    "already_member",
    "approval_pending",
    "failed",
    "rate_limited",
)

V1_STATUS_TO_COLLECTED = {
    "pending": "pending_validation",
    "processing": "pending_validation",
    "joined": "joined",
    "already_joined": "already_member",
    "approval_required": "approval_pending",
    "invalid": "invalid",
    "expired": "expired",
    "failed": "failed",
    "rate_limited": "rate_limited",
}

QUEUE_ITEM_COLUMNS = (
    "id",
    "queue_id",
    "position",
    "link_type",
    "normalized_url",
    "public_username",
    "invite_url_encrypted",
    "fingerprint",
    "community_id",
    "community_username",
    "community_title",
    "status",
    "error_code",
    "error_message",
    "retry_at",
    "attempt_count",
    "created_at",
    "updated_at",
    "processed_at",
)

ACTIVITY_LOG_COLUMNS = (
    "id",
    "event_type",
    "queue_id",
    "queue_item_id",
    "message",
    "details_json",
    "created_at",
)

ACCOUNT_COLUMNS = (
    "id",
    "telegram_user_id",
    "username",
    "display_name",
    "phone_masked",
    "session_file",
    "is_authorized",
    "connected_at",
    "last_verified_at",
    "created_at",
    "updated_at",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    rendered = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({rendered})"


def _create_telegram_account_v2() -> None:
    op.create_table(
        "telegram_account",
        sa.Column("id", sa.Integer(), nullable=False, autoincrement=True),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=True),
        sa.Column("username", sa.String(length=64), nullable=True),
        sa.Column("display_name", sa.String(length=255), nullable=True),
        sa.Column("phone_masked", sa.String(length=32), nullable=True),
        sa.Column("session_file", sa.String(length=255), nullable=True),
        sa.Column("is_authorized", sa.Boolean(), nullable=False),
        sa.Column("account_kind", sa.String(length=20), nullable=False),
        sa.Column("connection_status", sa.String(length=20), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            _in("account_kind", ACCOUNT_KINDS),
            name="account_kind_valid",
        ),
        sa.CheckConstraint(
            _in("connection_status", CONNECTION_STATUSES),
            name="connection_status_valid",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_telegram_account"),
        sa.UniqueConstraint(
            "telegram_user_id",
            name="uq_telegram_account_telegram_user_id",
        ),
        sqlite_autoincrement=True,
    )


def _create_telegram_account_v1() -> None:
    op.create_table(
        "telegram_account",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=True),
        sa.Column("username", sa.String(length=64), nullable=True),
        sa.Column("display_name", sa.String(length=255), nullable=True),
        sa.Column("phone_masked", sa.String(length=32), nullable=True),
        sa.Column("session_file", sa.String(length=255), nullable=True),
        sa.Column("is_authorized", sa.Boolean(), nullable=False),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_telegram_account_single_row"),
        sa.PrimaryKeyConstraint("id", name="pk_telegram_account"),
        sa.UniqueConstraint(
            "telegram_user_id",
            name="uq_telegram_account_telegram_user_id",
        ),
    )


def _create_queues_v2() -> None:
    op.create_table(
        "queues",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("account_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(_in("status", QUEUE_STATUSES), name="status_valid"),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["telegram_account.id"],
            name="fk_queues_account_id_telegram_account",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_queues"),
    )


def _create_queues_v1() -> None:
    op.create_table(
        "queues",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(_in("status", QUEUE_STATUSES), name="ck_queues_status_valid"),
        sa.PrimaryKeyConstraint("id", name="pk_queues"),
    )


def _create_collected_links_v2() -> None:
    op.create_table(
        "collected_links",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("link_type", sa.String(length=20), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("original_url", sa.Text(), nullable=True),
        sa.Column("normalized_url", sa.Text(), nullable=True),
        sa.Column("public_username", sa.String(length=64), nullable=True),
        sa.Column("invite_url_encrypted", sa.Text(), nullable=True),
        sa.Column("community_id", sa.BigInteger(), nullable=True),
        sa.Column("community_name", sa.String(length=255), nullable=True),
        sa.Column("community_username", sa.String(length=64), nullable=True),
        sa.Column("access_requirement", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("manual_override_status", sa.String(length=24), nullable=True),
        sa.Column("manual_override_note", sa.Text(), nullable=True),
        sa.Column("manual_override_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_validated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("validation_evidence_code", sa.String(length=64), nullable=True),
        sa.Column("validation_evidence_message", sa.Text(), nullable=True),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            _in("link_type", LINK_TYPES),
            name="link_type_valid",
        ),
        sa.CheckConstraint(
            "(link_type = 'public_username' AND public_username IS NOT NULL "
            "AND original_url IS NOT NULL AND invite_url_encrypted IS NULL) "
            "OR (link_type = 'private_invite' AND invite_url_encrypted IS NOT NULL "
            "AND public_username IS NULL AND original_url IS NULL)",
            name="link_payload_matches_type",
        ),
        sa.CheckConstraint(
            _in("access_requirement", ACCESS_REQUIREMENTS),
            name="access_requirement_valid",
        ),
        sa.CheckConstraint(
            _in("status", COLLECTED_LINK_STATUSES),
            name="status_valid",
        ),
        sa.CheckConstraint(
            "manual_override_status IS NULL OR "
            + _in("manual_override_status", COLLECTED_LINK_STATUSES),
            name="manual_override_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["telegram_account.id"],
            name="fk_collected_links_account_id_telegram_account",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_collected_links"),
        sa.UniqueConstraint(
            "account_id",
            "fingerprint",
            name="uq_collected_links_account_fingerprint",
        ),
    )


def _create_account_settings_v2() -> None:
    op.create_table(
        "account_settings",
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["telegram_account.id"],
            name="fk_account_settings_account_id_telegram_account",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("account_id", "key", name="pk_account_settings"),
    )


def _create_queue_items_v2() -> None:
    op.create_table(
        "queue_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("queue_id", sa.Integer(), nullable=False),
        sa.Column("collected_link_id", sa.Integer(), nullable=True),
        sa.Column("batch_number", sa.Integer(), nullable=True),
        sa.Column("batch_position", sa.Integer(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("link_type", sa.String(length=20), nullable=False),
        sa.Column("normalized_url", sa.Text(), nullable=True),
        sa.Column("public_username", sa.String(length=64), nullable=True),
        sa.Column("invite_url_encrypted", sa.Text(), nullable=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("community_id", sa.BigInteger(), nullable=True),
        sa.Column("community_username", sa.String(length=64), nullable=True),
        sa.Column("community_title", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            _in("link_type", LINK_TYPES),
            name="link_type_valid",
        ),
        sa.CheckConstraint(
            "(link_type = 'public_username' AND public_username IS NOT NULL AND invite_url_encrypted IS NULL) "
            "OR (link_type = 'private_invite' AND invite_url_encrypted IS NOT NULL AND public_username IS NULL)",
            name="link_payload_matches_type",
        ),
        sa.CheckConstraint(
            _in("status", ITEM_STATUSES),
            name="status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["queue_id"],
            ["queues.id"],
            name="fk_queue_items_queue_id_queues",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["collected_link_id"],
            ["collected_links.id"],
            name="fk_queue_items_collected_link_id_collected_links",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_queue_items"),
        sa.UniqueConstraint(
            "queue_id",
            "fingerprint",
            name="uq_queue_items_queue_fingerprint",
        ),
    )


def _create_queue_items_v1() -> None:
    op.create_table(
        "queue_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("queue_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("link_type", sa.String(length=20), nullable=False),
        sa.Column("normalized_url", sa.Text(), nullable=True),
        sa.Column("public_username", sa.String(length=64), nullable=True),
        sa.Column("invite_url_encrypted", sa.Text(), nullable=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("community_id", sa.BigInteger(), nullable=True),
        sa.Column("community_username", sa.String(length=64), nullable=True),
        sa.Column("community_title", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            _in("link_type", LINK_TYPES),
            name="ck_queue_items_link_type_valid",
        ),
        sa.CheckConstraint(
            "(link_type = 'public_username' AND public_username IS NOT NULL AND invite_url_encrypted IS NULL) "
            "OR (link_type = 'private_invite' AND invite_url_encrypted IS NOT NULL AND public_username IS NULL)",
            name="ck_queue_items_link_payload_matches_type",
        ),
        sa.CheckConstraint(
            _in("status", ITEM_STATUSES),
            name="ck_queue_items_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["queue_id"],
            ["queues.id"],
            name="fk_queue_items_queue_id_queues",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_queue_items"),
        sa.UniqueConstraint(
            "queue_id",
            "fingerprint",
            name="uq_queue_items_queue_fingerprint",
        ),
    )


def _create_activity_logs_v2() -> None:
    op.create_table(
        "activity_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("queue_id", sa.Integer(), nullable=True),
        sa.Column("queue_item_id", sa.Integer(), nullable=True),
        sa.Column("account_id", sa.Integer(), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("details_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["queue_id"],
            ["queues.id"],
            name="fk_activity_logs_queue_id_queues",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["queue_item_id"],
            ["queue_items.id"],
            name="fk_activity_logs_queue_item_id_queue_items",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["telegram_account.id"],
            name="fk_activity_logs_account_id_telegram_account",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_activity_logs"),
    )


def _create_activity_logs_v1() -> None:
    op.create_table(
        "activity_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("queue_id", sa.Integer(), nullable=True),
        sa.Column("queue_item_id", sa.Integer(), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("details_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["queue_id"],
            ["queues.id"],
            name="fk_activity_logs_queue_id_queues",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["queue_item_id"],
            ["queue_items.id"],
            name="fk_activity_logs_queue_item_id_queue_items",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_activity_logs"),
    )


def _create_v2_indexes() -> None:
    op.create_index("ix_queues_account_id", "queues", ["account_id"])
    op.create_index("ix_queue_items_queue_id", "queue_items", ["queue_id"])
    op.create_index("ix_queue_items_status", "queue_items", ["status"])
    op.create_index("ix_queue_items_retry_at", "queue_items", ["retry_at"])
    op.create_index(
        "ix_queue_items_collected_link_id",
        "queue_items",
        ["collected_link_id"],
    )
    op.create_index(
        "ix_queue_items_queue_batch",
        "queue_items",
        ["queue_id", "batch_number"],
    )

    op.create_index("ix_activity_logs_created_at", "activity_logs", ["created_at"])
    op.create_index("ix_activity_logs_queue_id", "activity_logs", ["queue_id"])
    op.create_index(
        "ix_activity_logs_queue_item_id",
        "activity_logs",
        ["queue_item_id"],
    )
    op.create_index("ix_activity_logs_account_id", "activity_logs", ["account_id"])
    op.create_index(
        "ix_activity_logs_account_created_at",
        "activity_logs",
        ["account_id", "created_at"],
    )

    op.create_index(
        "ix_collected_links_account_id",
        "collected_links",
        ["account_id"],
    )
    op.create_index(
        "ix_collected_links_account_status",
        "collected_links",
        ["account_id", "status"],
    )
    op.create_index(
        "ix_collected_links_account_added",
        "collected_links",
        ["account_id", "added_at"],
    )


def _create_v1_indexes() -> None:
    op.create_index("ix_queue_items_queue_id", "queue_items", ["queue_id"])
    op.create_index("ix_queue_items_status", "queue_items", ["status"])
    op.create_index("ix_queue_items_retry_at", "queue_items", ["retry_at"])
    op.create_index("ix_activity_logs_created_at", "activity_logs", ["created_at"])
    op.create_index("ix_activity_logs_queue_id", "activity_logs", ["queue_id"])
    op.create_index(
        "ix_activity_logs_queue_item_id",
        "activity_logs",
        ["queue_item_id"],
    )


def _mapping_params(row: sa.RowMapping, columns: tuple[str, ...]) -> dict[str, object]:
    return {column: row[column] for column in columns}


def _check_foreign_keys(bind: sa.Connection) -> None:
    violations = bind.execute(sa.text("PRAGMA foreign_key_check")).fetchall()
    if violations:
        raise RuntimeError(
            f"V2 migration left {len(violations)} foreign key violation(s); restoring backup"
        )


def upgrade() -> None:
    bind = op.get_bind()

    # 1. telegram_account: single row -> multi-account records.
    op.rename_table("telegram_account", "_v1_telegram_account")
    _create_telegram_account_v2()
    bind.execute(
        sa.text(
            "INSERT INTO telegram_account ("
            "id, telegram_user_id, username, display_name, phone_masked, session_file, "
            "is_authorized, account_kind, connection_status, removed_at, connected_at, "
            "last_verified_at, created_at, updated_at"
            ") SELECT id, telegram_user_id, username, display_name, phone_masked, session_file, "
            "is_authorized, 'telegram', "
            "CASE WHEN is_authorized THEN 'connected' ELSE 'disconnected' END, NULL, "
            "connected_at, last_verified_at, created_at, updated_at "
            "FROM _v1_telegram_account ORDER BY id"
        )
    )

    owner_account_id = bind.execute(
        sa.text(
            "SELECT id FROM telegram_account "
            "WHERE account_kind = 'telegram' ORDER BY id LIMIT 1"
        )
    ).scalar()
    if owner_account_id is None:
        has_v1_data = False
        for table in ("queues", "queue_items", "activity_logs"):
            count = bind.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
            if count:
                has_v1_data = True
                break
        if has_v1_data:
            bind.execute(
                sa.text(
                    "INSERT INTO telegram_account ("
                    "display_name, is_authorized, account_kind, connection_status, "
                    "removed_at, created_at, updated_at"
                    ") VALUES ("
                    "'Legacy V1 data', 0, 'legacy_v1', 'disconnected', NULL, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            owner_account_id = bind.execute(
                sa.text(
                    "SELECT id FROM telegram_account "
                    "WHERE account_kind = 'legacy_v1' ORDER BY id DESC LIMIT 1"
                )
            ).scalar_one()
    op.drop_table("_v1_telegram_account")

    # 2. queues: add account ownership (all existing rows belong to the owner).
    op.rename_table("queues", "_v1_queues")
    _create_queues_v2()
    bind.execute(
        sa.text(
            "INSERT INTO queues ("
            "id, name, status, created_at, updated_at, started_at, paused_at, "
            "stopped_at, completed_at, account_id"
            ") SELECT id, name, status, created_at, updated_at, started_at, paused_at, "
            "stopped_at, completed_at, :owner_account_id FROM _v1_queues"
        ),
        {"owner_account_id": owner_account_id},
    )

    # 3. collected links and account settings tables.
    _create_collected_links_v2()
    _create_account_settings_v2()

    # 4. Create one collected link per V1 queue item (deduplicated per account).
    old_items = bind.execute(
        sa.text(
            "SELECT id, queue_id, position, link_type, normalized_url, public_username, "
            "invite_url_encrypted, fingerprint, community_id, community_username, "
            "community_title, status, error_code, error_message, created_at, updated_at "
            "FROM queue_items ORDER BY queue_id, position, id"
        )
    ).mappings().all()
    collected_link_by_fingerprint: dict[str, int] = {}
    collected_link_id_by_item: dict[int, int] = {}
    for row in old_items:
        if owner_account_id is None:
            raise RuntimeError("V1 queue items exist without a migration owner account")
        fingerprint = str(row["fingerprint"])
        link_id = collected_link_by_fingerprint.get(fingerprint)
        if link_id is None:
            link_type = str(row["link_type"])
            public_username = row["public_username"]
            normalized_url = row["normalized_url"]
            if link_type == "public_username":
                original_url = normalized_url or (
                    f"https://t.me/{public_username}" if public_username else None
                )
                link_normalized_url = normalized_url or original_url
                invite_url_encrypted = None
            else:
                original_url = None
                link_normalized_url = None
                # Ciphertext is already bound to the existing "queue-invite-url"
                # purpose; copied unchanged so no plaintext invite is exposed.
                invite_url_encrypted = row["invite_url_encrypted"]
            added_at = row["created_at"] or row["updated_at"] or "CURRENT_TIMESTAMP"
            updated_at = row["updated_at"] or added_at
            inserted = bind.execute(
                sa.text(
                    "INSERT INTO collected_links ("
                    "account_id, link_type, fingerprint, original_url, normalized_url, "
                    "public_username, invite_url_encrypted, community_id, community_name, "
                    "community_username, access_requirement, status, "
                    "validation_evidence_code, validation_evidence_message, "
                    "added_at, updated_at"
                    ") VALUES ("
                    ":account_id, :link_type, :fingerprint, :original_url, :normalized_url, "
                    ":public_username, :invite_url_encrypted, :community_id, :community_name, "
                    ":community_username, :access_requirement, :status, "
                    ":validation_evidence_code, :validation_evidence_message, "
                    ":added_at, :updated_at)"
                ),
                {
                    "account_id": owner_account_id,
                    "link_type": link_type,
                    "fingerprint": fingerprint,
                    "original_url": original_url,
                    "normalized_url": link_normalized_url,
                    "public_username": public_username,
                    "invite_url_encrypted": invite_url_encrypted,
                    "community_id": row["community_id"],
                    "community_name": row["community_title"],
                    "community_username": row["community_username"],
                    "access_requirement": (
                        "approval_required"
                        if row["status"] == "approval_required"
                        else "unknown"
                    ),
                    "status": V1_STATUS_TO_COLLECTED.get(str(row["status"]), "failed"),
                    "validation_evidence_code": row["error_code"],
                    "validation_evidence_message": row["error_message"],
                    "added_at": added_at,
                    "updated_at": updated_at,
                },
            )
            link_id = int(inserted.lastrowid)
            collected_link_by_fingerprint[fingerprint] = link_id
        collected_link_id_by_item[int(row["id"])] = link_id

    # 5. queue_items: link to collected links and reserve batch fields.
    op.rename_table("queue_items", "_v1_queue_items")
    _create_queue_items_v2()
    old_items_again = bind.execute(
        sa.text(
            "SELECT id, queue_id, position, link_type, normalized_url, public_username, "
            "invite_url_encrypted, fingerprint, community_id, community_username, "
            "community_title, status, error_code, error_message, retry_at, attempt_count, "
            "created_at, updated_at, processed_at FROM _v1_queue_items ORDER BY id"
        )
    ).mappings().all()
    for row in old_items_again:
        params = _mapping_params(row, QUEUE_ITEM_COLUMNS)
        params["collected_link_id"] = collected_link_id_by_item.get(int(row["id"]))
        bind.execute(
            sa.text(
                "INSERT INTO queue_items ("
                "id, queue_id, collected_link_id, batch_number, batch_position, position, "
                "link_type, normalized_url, public_username, invite_url_encrypted, "
                "fingerprint, community_id, community_username, community_title, status, "
                "error_code, error_message, retry_at, attempt_count, created_at, "
                "updated_at, processed_at"
                ") VALUES ("
                ":id, :queue_id, :collected_link_id, NULL, NULL, :position, "
                ":link_type, :normalized_url, :public_username, :invite_url_encrypted, "
                ":fingerprint, :community_id, :community_username, :community_title, :status, "
                ":error_code, :error_message, :retry_at, :attempt_count, :created_at, "
                ":updated_at, :processed_at)"
            ),
            params,
        )

    # 6. activity_logs: attribute all legacy activity to the owner account.
    op.rename_table("activity_logs", "_v1_activity_logs")
    _create_activity_logs_v2()
    bind.execute(
        sa.text(
            "INSERT INTO activity_logs ("
            "id, event_type, queue_id, queue_item_id, account_id, message, details_json, created_at"
            ") SELECT id, event_type, queue_id, queue_item_id, :owner_account_id, "
            "message, details_json, created_at FROM _v1_activity_logs"
        ),
        {"owner_account_id": owner_account_id},
    )

    # 7. Drop legacy table copies after all data has been copied.
    op.drop_table("_v1_activity_logs")
    op.drop_table("_v1_queue_items")
    op.drop_table("_v1_queues")

    _create_v2_indexes()
    _check_foreign_keys(bind)


def downgrade() -> None:
    bind = op.get_bind()

    account_count = bind.execute(sa.text("SELECT COUNT(*) FROM telegram_account")).scalar_one()
    legacy_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM telegram_account WHERE account_kind != 'telegram'")
    ).scalar_one()
    if account_count > 1 or legacy_count > 0:
        raise RuntimeError(
            "Cannot downgrade a V2 database with multiple or legacy accounts; "
            "restore the pre-migration backup instead."
        )
    account_row = bind.execute(
        sa.text(
            "SELECT id, telegram_user_id, username, display_name, phone_masked, "
            "session_file, is_authorized, connected_at, last_verified_at, "
            "created_at, updated_at FROM telegram_account LIMIT 1"
        )
    ).mappings().first()

    op.drop_table("collected_links")
    op.drop_table("account_settings")

    # queues -> V1 shape
    op.rename_table("queues", "_v2_queues")
    _create_queues_v1()
    bind.execute(
        sa.text(
            "INSERT INTO queues ("
            "id, name, status, created_at, updated_at, started_at, paused_at, "
            "stopped_at, completed_at"
            ") SELECT id, name, status, created_at, updated_at, started_at, paused_at, "
            "stopped_at, completed_at FROM _v2_queues"
        )
    )
    op.drop_table("_v2_queues")

    # queue_items -> V1 shape
    op.rename_table("queue_items", "_v2_queue_items")
    _create_queue_items_v1()
    bind.execute(
        sa.text(
            "INSERT INTO queue_items ("
            "id, queue_id, position, link_type, normalized_url, public_username, "
            "invite_url_encrypted, fingerprint, community_id, community_username, "
            "community_title, status, error_code, error_message, retry_at, attempt_count, "
            "created_at, updated_at, processed_at"
            ") SELECT id, queue_id, position, link_type, normalized_url, public_username, "
            "invite_url_encrypted, fingerprint, community_id, community_username, "
            "community_title, status, error_code, error_message, retry_at, attempt_count, "
            "created_at, updated_at, processed_at FROM _v2_queue_items"
        )
    )
    op.drop_table("_v2_queue_items")

    # activity_logs -> V1 shape
    op.rename_table("activity_logs", "_v2_activity_logs")
    _create_activity_logs_v1()
    bind.execute(
        sa.text(
            "INSERT INTO activity_logs ("
            "id, event_type, queue_id, queue_item_id, message, details_json, created_at"
            ") SELECT id, event_type, queue_id, queue_item_id, message, details_json, "
            "created_at FROM _v2_activity_logs"
        )
    )
    op.drop_table("_v2_activity_logs")

    # telegram_account -> V1 single-row shape
    op.rename_table("telegram_account", "_v2_telegram_account")
    _create_telegram_account_v1()
    if account_row is not None:
        bind.execute(
            sa.text(
                "INSERT INTO telegram_account ("
                "id, telegram_user_id, username, display_name, phone_masked, session_file, "
                "is_authorized, connected_at, last_verified_at, created_at, updated_at"
                ") VALUES ("
                "1, :telegram_user_id, :username, :display_name, :phone_masked, :session_file, "
                ":is_authorized, :connected_at, :last_verified_at, :created_at, :updated_at)"
            ),
            _mapping_params(
                account_row,
                (
                    "telegram_user_id",
                    "username",
                    "display_name",
                    "phone_masked",
                    "session_file",
                    "is_authorized",
                    "connected_at",
                    "last_verified_at",
                    "created_at",
                    "updated_at",
                ),
            ),
        )
    op.drop_table("_v2_telegram_account")

    _create_v1_indexes()
    _check_foreign_keys(bind)
