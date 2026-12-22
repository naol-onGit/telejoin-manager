"""Queue and queue item models.

Queue items store public usernames in plain text. Private invitation URLs are
stored encrypted (``invite_url_encrypted``) and are deduplicated through a
keyed HMAC fingerprint so plaintext invite codes never appear in the database.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, utcnow
from app.models.enums import ItemStatus, LinkType, QueueStatus, sql_in


class Queue(Base):
    __tablename__ = "queues"
    __table_args__ = (
        CheckConstraint(sql_in("status", QueueStatus), name="status_valid"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="Join queue")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=QueueStatus.IDLE.value
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    items: Mapped[list[QueueItem]] = relationship(
        back_populates="queue",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="QueueItem.position",
    )


class QueueItem(Base):
    __tablename__ = "queue_items"
    __table_args__ = (
        CheckConstraint(sql_in("status", ItemStatus), name="status_valid"),
        CheckConstraint(sql_in("link_type", LinkType), name="link_type_valid"),
        CheckConstraint(
            "(link_type = 'public_username' AND public_username IS NOT NULL AND invite_url_encrypted IS NULL) "
            "OR (link_type = 'private_invite' AND invite_url_encrypted IS NOT NULL AND public_username IS NULL)",
            name="link_payload_matches_type",
        ),
        UniqueConstraint("queue_id", "fingerprint", name="uq_queue_items_queue_fingerprint"),
        Index("ix_queue_items_queue_id", "queue_id"),
        Index("ix_queue_items_status", "status"),
        Index("ix_queue_items_retry_at", "retry_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    queue_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("queues.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    link_type: Mapped[str] = mapped_column(String(20), nullable=False)
    normalized_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    public_username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    invite_url_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)

    community_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    community_username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    community_title: Mapped[str | None] = mapped_column(String(255), nullable=True)

    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ItemStatus.PENDING.value
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    queue: Mapped[Queue] = relationship(back_populates="items")
