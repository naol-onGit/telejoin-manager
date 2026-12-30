"""Safe activity log entries.

Messages and JSON details must never contain login codes, two-step passwords,
API tokens, session material, or plaintext private invitation URLs.

V2 attributes log rows to an account. ``account_id`` stays nullable during the
incremental migration so existing V1 services remain compatible.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class ActivityLog(Base):
    __tablename__ = "activity_logs"
    __table_args__ = (
        Index("ix_activity_logs_created_at", "created_at"),
        Index("ix_activity_logs_queue_id", "queue_id"),
        Index("ix_activity_logs_queue_item_id", "queue_item_id"),
        Index("ix_activity_logs_account_id", "account_id"),
        Index("ix_activity_logs_account_created_at", "account_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    queue_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("queues.id", ondelete="SET NULL"), nullable=True
    )
    queue_item_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("queue_items.id", ondelete="SET NULL"), nullable=True
    )
    account_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("telegram_account.id", ondelete="SET NULL"), nullable=True
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
