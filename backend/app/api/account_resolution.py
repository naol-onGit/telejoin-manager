"""Shared account selection for V1-compatible API routes."""

from __future__ import annotations

from fastapi import Request
from sqlalchemy import select

from app.models.enums import AccountKind
from app.models.queue import Queue
from app.models.telegram_account import TelegramAccount


async def _has_queue(session: object, account_id: int | None) -> bool:
    statement = select(Queue.id).limit(1)
    if account_id is None:
        statement = statement.where(Queue.account_id.is_(None))
    else:
        statement = statement.where(Queue.account_id == account_id)
    return (await session.execute(statement)).scalar_one_or_none() is not None  # type: ignore[attr-defined]


async def resolve_v1_account_id(request: Request) -> int | None:
    """Resolve the V1-compatible data owner without contacting Telegram.

    Preference order:
    1. Lowest-id active real Telegram account (the V1 primary account).
    2. Hidden read-only ``legacy_v1`` account when only migrated data exists.
    3. ``None`` for unscoped pre-account V1 data.

    V1 allowed adding links before signing in, so an unscoped queue may exist
    when the primary account is created later. When the primary account has no
    queue yet, V1 routes keep using that unscoped queue for compatibility.
    """

    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is None:
        return None
    async with session_factory() as session:
        real = (
            await session.execute(
                select(TelegramAccount.id)
                .where(
                    TelegramAccount.account_kind == AccountKind.TELEGRAM.value,
                    TelegramAccount.removed_at.is_(None),
                )
                .order_by(TelegramAccount.id.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if real is not None:
            primary_id = int(real)
            if not await _has_queue(session, primary_id) and await _has_queue(
                session, None
            ):
                return None
            return primary_id
        legacy = (
            await session.execute(
                select(TelegramAccount.id)
                .where(
                    TelegramAccount.account_kind == AccountKind.LEGACY_V1.value,
                    TelegramAccount.removed_at.is_(None),
                )
                .order_by(TelegramAccount.id.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
        return int(legacy) if legacy is not None else None
