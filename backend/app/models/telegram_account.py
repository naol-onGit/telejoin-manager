"""Telegram account records.

V1 stored exactly one account in row ``id = 1``. V2 supports multiple
independent accounts; each account owns its own encrypted session file and
account-scoped data. ``legacy_v1`` rows preserve V1 queue/history data when no
V1 account record existed at migration time and are never connectable.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow
from app.models.enums import AccountKind, ConnectionStatus, sql_in


class TelegramAccount(Base):
    __tablename__ = "telegram_account"
    __table_args__ = (
        CheckConstraint(sql_in("account_kind", AccountKind), name="account_kind_valid"),
        CheckConstraint(
            sql_in("connection_status", ConnectionStatus),
            name="connection_status_valid",
        ),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, unique=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone_masked: Mapped[str | None] = mapped_column(String(32), nullable=True)
    session_file: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    account_kind: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=AccountKind.TELEGRAM.value,
    )
    connection_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=ConnectionStatus.DISCONNECTED.value,
    )
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
