"""Initial TeleJoin Manager schema.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-20

Creates the single-account record, queues, queue items, safe activity logs,
and key/value settings tables.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _in(column: str, values: tuple[str, ...]) -> str:
    rendered = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({rendered})"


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


def upgrade() -> None:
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
        sa.UniqueConstraint("telegram_user_id", name="uq_telegram_account_telegram_user_id"),
    )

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
        sa.CheckConstraint(_in("link_type", LINK_TYPES), name="ck_queue_items_link_type_valid"),
        sa.CheckConstraint(
            "(link_type = 'public_username' AND public_username IS NOT NULL AND invite_url_encrypted IS NULL) "
            "OR (link_type = 'private_invite' AND invite_url_encrypted IS NOT NULL AND public_username IS NULL)",
            name="ck_queue_items_link_payload_matches_type",
        ),
        sa.CheckConstraint(_in("status", ITEM_STATUSES), name="ck_queue_items_status_valid"),
        sa.ForeignKeyConstraint(
            ["queue_id"], ["queues.id"], name="fk_queue_items_queue_id_queues", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_queue_items"),
        sa.UniqueConstraint("queue_id", "fingerprint", name="uq_queue_items_queue_fingerprint"),
    )
    op.create_index("ix_queue_items_queue_id", "queue_items", ["queue_id"], unique=False)
    op.create_index("ix_queue_items_status", "queue_items", ["status"], unique=False)
    op.create_index("ix_queue_items_retry_at", "queue_items", ["retry_at"], unique=False)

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
            ["queue_id"], ["queues.id"], name="fk_activity_logs_queue_id_queues", ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["queue_item_id"],
            ["queue_items.id"],
            name="fk_activity_logs_queue_item_id_queue_items",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_activity_logs"),
    )
    op.create_index("ix_activity_logs_created_at", "activity_logs", ["created_at"], unique=False)
    op.create_index("ix_activity_logs_queue_id", "activity_logs", ["queue_id"], unique=False)
    op.create_index(
        "ix_activity_logs_queue_item_id", "activity_logs", ["queue_item_id"], unique=False
    )

    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key", name="pk_app_settings"),
    )


def downgrade() -> None:
    op.drop_table("app_settings")

    op.drop_index("ix_activity_logs_queue_item_id", table_name="activity_logs")
    op.drop_index("ix_activity_logs_queue_id", table_name="activity_logs")
    op.drop_index("ix_activity_logs_created_at", table_name="activity_logs")
    op.drop_table("activity_logs")

    op.drop_index("ix_queue_items_retry_at", table_name="queue_items")
    op.drop_index("ix_queue_items_status", table_name="queue_items")
    op.drop_index("ix_queue_items_queue_id", table_name="queue_items")
    op.drop_table("queue_items")

    op.drop_table("queues")
    op.drop_table("telegram_account")
