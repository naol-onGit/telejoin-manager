"""Shared account ownership guards for account-scoped V2 data.

V2 data (collected links, queues, history, dashboard) belongs to one Telegram
account. The service layer calls these helpers so ownership and read-only
legacy rules are enforced even if an API route is bypassed in a test.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import AccountKind
from app.models.telegram_account import TelegramAccount


class AccountScopeError(Exception):
    """A safe, structured account ownership/access error."""

    def __init__(
        self,
        code: str,
        message: str,
        hint: str,
        *,
        http_status: int = 400,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.http_status = http_status
        self.retry_after = retry_after


async def require_account(
    session: AsyncSession,
    account_id: int,
    *,
    writable: bool = False,
    allow_removed: bool = False,
) -> TelegramAccount:
    """Load an account and enforce V2 ownership/read-only rules.

    Reads are allowed for the hidden read-only ``legacy_v1`` account so old
    data remains inspectable. Any mutation targeting that account is rejected.
    """

    account = await session.get(TelegramAccount, account_id)
    if account is None or (account.removed_at is not None and not allow_removed):
        raise AccountScopeError(
            "account_not_found",
            "Telegram account was not found.",
            "Refresh the account list and try again.",
            http_status=404,
        )
    if account.account_kind != AccountKind.TELEGRAM.value and writable:
        raise AccountScopeError(
            "legacy_account_read_only",
            "Legacy V1 data is read-only and cannot be changed.",
            "Use a signed-in Telegram account for new links and queues.",
            http_status=409,
        )
    return account
