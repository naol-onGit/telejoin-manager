"""Telethon sign-in and multi-account lifecycle for the local backend.

All Telegram traffic goes directly from this computer to Telegram. API hashes,
login codes, 2FA passwords, and session strings never appear in logs or API
responses. API credentials are stored once at application level, encrypted
with DPAPI-wrapped AES-256-GCM. Each Telegram account has its own encrypted
subscription session file under ``sessions/``; V1 keeps using
``telegram.session.enc`` for the migrated primary account.

Rate limits are surfaced to the user. ``flood_sleep_threshold=0`` prevents
Telethon from silently waiting out FloodWait errors, so the UI can show the
requested delay instead of pretending the request succeeded.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from telethon import TelegramClient, errors
from telethon.sessions import StringSession

from app.config import Settings
from app.models.collected_link import CollectedLink
from app.models.enums import AccountKind, ConnectionStatus
from app.models.queue import QueueItem
from app.models.telegram_account import TelegramAccount
from app.services.session_crypto import ProtectedKeyStore, SecretStorageError
from app.services.telegram_storage import CredentialsStore, SessionStore

ClientFactory = Callable[[str, int, str], Any]

SESSION_FILE_NAME = "telegram.session.enc"
logger = logging.getLogger("telejoin.telegram")


class TelegramAuthError(Exception):
    """A safe, structured Telegram error for the API and UI."""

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


@dataclass(frozen=True)
class AccountSnapshot:
    id: int | None
    telegram_user_id: int | None
    username: str | None
    display_name: str | None
    phone_masked: str | None
    connected_at: datetime | None
    last_verified_at: datetime | None
    account_kind: str
    connection_status: str
    removed_at: datetime | None
    connected: bool
    read_only: bool


@dataclass(frozen=True)
class AccountStatus:
    connected: bool
    account: AccountSnapshot | None
    credentials_saved: bool


@dataclass(frozen=True)
class AuthStartResult:
    phone_masked: str
    code_type: str | None
    timeout_seconds: int | None
    next_code_type: str | None
    target_account_id: int | None = None


@dataclass(frozen=True)
class AuthVerifyResult:
    status: str
    account: AccountSnapshot | None = None


@dataclass
class _PendingLogin:
    client: Any
    phone: str
    phone_masked: str
    phone_code_hash: str
    api_id: int
    api_hash: str
    code_type: str | None
    timeout_seconds: int | None
    next_code_type: str | None
    target_account_id: int | None = None
    compat_primary: bool = False
    password_required: bool = False


def default_client_factory(session_string: str, api_id: int, api_hash: str) -> TelegramClient:
    """Create a Telethon client that never sleeps through FloodWait errors."""

    return TelegramClient(
        StringSession(session_string),
        api_id,
        api_hash,
        timeout=20,
        connection_retries=2,
        request_retries=2,
        auto_reconnect=True,
        flood_sleep_threshold=0,
    )


def mask_phone(phone: str | None) -> str | None:
    """Return a display-safe phone number such as ``+14***23``."""

    if not phone:
        return None
    cleaned = "".join(character for character in phone if character.isdigit() or character == "+")
    if len(cleaned) <= 5:
        return "***"
    prefix = cleaned[:3] if cleaned.startswith("+") else cleaned[:2]
    return f"{prefix}***{cleaned[-2:]}"


def _clean_phone(phone: str) -> str:
    cleaned = "".join(
        character for character in phone.strip() if character.isdigit() or character == "+"
    )
    if (
        not cleaned
        or cleaned.count("+") > 1
        or ("+" in cleaned and not cleaned.startswith("+"))
        or len(cleaned) < 6
        or len(cleaned) > 20
    ):
        raise TelegramAuthError(
            "phone_invalid",
            "Enter a valid phone number in international format.",
            "Include the country code, for example +14155550123.",
        )
    return cleaned


def _display_name(user: Any) -> str:
    parts = [
        part.strip()
        for part in (getattr(user, "first_name", None), getattr(user, "last_name", None))
        if isinstance(part, str) and part.strip()
    ]
    if parts:
        return " ".join(parts)[:255]
    username = getattr(user, "username", None)
    if isinstance(username, str) and username.strip():
        return f"@{username.strip()}"[:255]
    return "Telegram account"


def _type_name(value: Any) -> str | None:
    if value is None:
        return None
    return type(value).__name__[:64]


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _valid_session_file(name: str | None) -> str | None:
    """Return a safe session filename or ``None`` when missing/invalid."""

    if not isinstance(name, str):
        return None
    cleaned = name.strip()
    if not cleaned or len(cleaned) > 255 or cleaned in {".", ".."}:
        return None
    if cleaned != Path(cleaned).name or not cleaned.endswith(".enc"):
        return None
    return cleaned


def _default_session_file(account_id: int) -> str:
    if account_id == 1:
        return SESSION_FILE_NAME
    return f"account-{account_id}.session.enc"


def _safe_error_name(error: BaseException) -> str:
    return type(error).__name__


def _map_error(error: BaseException) -> TelegramAuthError:
    """Translate Telethon and transport errors into safe structured errors."""

    if isinstance(error, TelegramAuthError):
        return error
    if isinstance(error, errors.FloodWaitError):
        seconds = max(0, int(getattr(error, "seconds", 0) or 0))
        return TelegramAuthError(
            "flood_wait",
            f"Telegram asked to wait {seconds} seconds before trying again.",
            "Wait for the requested time, then retry. TeleJoin never bypasses Telegram limits.",
            http_status=429,
            retry_after=seconds,
        )
    if isinstance(error, errors.PhoneNumberInvalidError):
        return TelegramAuthError(
            "phone_invalid",
            "Telegram did not accept this phone number.",
            "Check the country code and digits, then try again.",
        )
    if isinstance(error, errors.PhoneNumberBannedError):
        return TelegramAuthError(
            "phone_banned",
            "Telegram has restricted this phone number.",
            "Open the Telegram app to check the account status.",
        )
    if isinstance(error, errors.PhoneCodeInvalidError):
        return TelegramAuthError(
            "code_invalid",
            "The login code is incorrect.",
            "Check the code Telegram sent and try again.",
        )
    if isinstance(error, errors.PhoneCodeExpiredError):
        return TelegramAuthError(
            "code_expired",
            "The login code has expired.",
            "Request a new code and enter it promptly.",
        )
    if isinstance(error, errors.PhoneCodeEmptyError):
        return TelegramAuthError(
            "code_empty",
            "Enter the login code Telegram sent you.",
            "The code is usually 5 digits and arrives in the Telegram app.",
        )
    if isinstance(error, errors.PasswordHashInvalidError):
        return TelegramAuthError(
            "password_invalid",
            "The two-step verification password is incorrect.",
            "Enter the password you set in Telegram, then try again.",
        )
    if isinstance(error, errors.ApiIdInvalidError):
        return TelegramAuthError(
            "credentials_invalid",
            "Telegram rejected the API ID or API hash.",
            "Copy both values from my.telegram.org and try again.",
        )
    if isinstance(
        error,
        (
            errors.AuthKeyUnregisteredError,
            errors.SessionRevokedError,
            errors.SessionExpiredError,
            errors.AuthKeyInvalidError,
            errors.AuthKeyNotFound,
        ),
    ):
        return TelegramAuthError(
            "session_revoked",
            "Telegram no longer accepts this session.",
            "Sign in again with your phone number.",
            http_status=401,
        )
    if isinstance(error, errors.AuthKeyDuplicatedError):
        return TelegramAuthError(
            "session_conflict",
            "This Telegram session was used from another location.",
            "Sign in again; Telegram may require a new login code.",
            http_status=401,
        )
    if isinstance(error, (errors.UserDeactivatedError, errors.UserDeactivatedBanError)):
        return TelegramAuthError(
            "account_unavailable",
            "This Telegram account is not available.",
            "Check the account status in the Telegram app.",
            http_status=401,
        )
    if isinstance(error, errors.RPCError):
        return TelegramAuthError(
            "telegram_error",
            f"Telegram rejected the request ({_safe_error_name(error)}).",
            "Check your details and try again.",
            http_status=502,
        )
    if isinstance(error, (asyncio.TimeoutError, TimeoutError, ConnectionError, OSError)):
        return TelegramAuthError(
            "network_error",
            "Could not reach Telegram.",
            "Check your internet connection, then try again.",
            http_status=502,
        )
    if isinstance(error, SecretStorageError):
        return TelegramAuthError(
            "storage_error",
            "Local secure storage failed.",
            "Check that the data folder is writable, then try again.",
            http_status=500,
        )
    return TelegramAuthError(
        "auth_failed",
        "Telegram sign-in failed.",
        "Try again. If it keeps failing, open the logs folder for details.",
        http_status=502,
    )


class TelegramAuthService:
    """Multi-account Telegram sign-in, verification, and account lifecycle."""

    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        client_factory: ClientFactory | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._client_factory = client_factory or default_client_factory
        self._key_store = ProtectedKeyStore(settings.config_dir / "session.key")
        self._sessions_dir = settings.sessions_dir
        self._credentials = CredentialsStore(
            settings.config_dir / "telegram_credentials.enc",
            self._key_store,
        )
        self._pending: _PendingLogin | None = None
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------ credentials

    def credentials_configured(self) -> bool:
        """Report whether encrypted application-level credentials exist."""

        return self._credentials.exists()

    async def save_credentials(self, *, api_id: int, api_hash: str) -> bool:
        """Validate and save the application-level Telegram API credentials."""

        async with self._lock:
            validated_id, validated_hash = self._validate_credentials(api_id, api_hash)
            async with self._session_factory() as session:
                await self._ensure_key_write_allowed(session)
            # A challenge started with older credentials must not complete and
            # overwrite the newly saved values.
            await self._discard_pending()
            self._credentials.save(validated_id, validated_hash)
            logger.info("Telegram API credentials saved")
            return True

    async def delete_credentials(self) -> bool:
        """Delete application credentials when no Telegram account needs them."""

        async with self._lock:
            async with self._session_factory() as session:
                primary = await self._primary_account(session)
            if primary is not None or self._pending is not None:
                raise TelegramAuthError(
                    "credentials_in_use",
                    "Telegram API credentials are still needed by a saved account.",
                    "Remove the saved Telegram accounts before deleting the credentials.",
                    http_status=409,
                )
            self._credentials.delete()
            logger.info("Telegram API credentials removed")
            return False

    # ------------------------------------------------------------ account reads

    async def list_accounts(self) -> list[AccountSnapshot]:
        """List non-removed accounts, reconciling missing local session files."""

        async with self._lock:
            async with self._session_factory() as session:
                accounts = list(
                    (
                        await session.execute(
                            select(TelegramAccount)
                            .where(TelegramAccount.removed_at.is_(None))
                            .order_by(TelegramAccount.id.asc())
                        )
                    )
                    .scalars()
                    .all()
                )
                changed = False
                for account in accounts:
                    changed = self._reconcile_account(account) or changed
                if changed:
                    await session.commit()
                return [self._snapshot(account) for account in accounts]

    async def get_status(self) -> AccountStatus:
        """Return the primary V1-compatible account state without network I/O."""

        credentials_saved = self._credentials.exists()
        async with self._lock:
            async with self._session_factory() as session:
                account = await self._primary_account(session)
                if account is None:
                    return AccountStatus(False, None, credentials_saved)
                changed = self._reconcile_account(account)
                if changed:
                    await session.commit()
                connected = self._is_connected(account)
                if not connected and account.connection_status == ConnectionStatus.DISCONNECTED.value:
                    # V1 removed the account row on logout; keep that view while
                    # retaining the V2 row for account-scoped history/data.
                    return AccountStatus(False, None, credentials_saved)
                return AccountStatus(connected, self._snapshot(account), credentials_saved)

    # ------------------------------------------------------------ sign-in flows

    async def start_auth(
        self,
        *,
        api_id: int | None,
        api_hash: str | None,
        phone: str,
    ) -> AuthStartResult:
        """V1-compatible sign-in start; may accept inline app credentials."""

        return await self._start_auth(
            api_id=api_id,
            api_hash=api_hash,
            phone=phone,
            target_account_id=None,
            compat_primary=True,
            require_saved_credentials=False,
        )

    async def start_account_auth(
        self,
        *,
        phone: str,
        account_id: int | None = None,
    ) -> AuthStartResult:
        """Start sign-in for a new account or re-authentication of an existing one."""

        return await self._start_auth(
            api_id=None,
            api_hash=None,
            phone=phone,
            target_account_id=account_id,
            compat_primary=False,
            require_saved_credentials=True,
        )

    async def _start_auth(
        self,
        *,
        api_id: int | None,
        api_hash: str | None,
        phone: str,
        target_account_id: int | None,
        compat_primary: bool,
        require_saved_credentials: bool,
    ) -> AuthStartResult:
        async with self._lock:
            await self._discard_pending()
            cleaned_phone = _clean_phone(phone)
            masked = mask_phone(cleaned_phone) or "***"

            if target_account_id is not None:
                async with self._session_factory() as session:
                    target = await session.get(TelegramAccount, target_account_id)
                    self._require_connectable_account(target, account_id=target_account_id)

            if require_saved_credentials or api_id is None or api_hash is None or not api_hash.strip():
                stored = self._credentials.load()
                if stored is None:
                    raise TelegramAuthError(
                        "credentials_missing",
                        "Telegram API credentials are required.",
                        "Create an application at my.telegram.org, then save its API ID and API hash.",
                    )
                effective_id, effective_hash = stored
            else:
                effective_id, effective_hash = self._validate_credentials(api_id, api_hash)
            effective_hash = effective_hash.strip()
            if effective_id <= 0 or effective_id > 2_147_483_647 or len(effective_hash) > 256:
                raise TelegramAuthError(
                    "credentials_invalid",
                    "Enter a valid Telegram API ID and API hash.",
                    "Both values come from my.telegram.org; the API hash is 32 characters.",
                )

            try:
                client = await self._connect("", effective_id, effective_hash)
            except Exception as error:
                raise _map_error(error) from error

            try:
                sent = await client.send_code_request(cleaned_phone)
            except Exception as error:
                await self._safe_disconnect(client)
                raise _map_error(error) from error

            pending = _PendingLogin(
                client=client,
                phone=cleaned_phone,
                phone_masked=masked,
                phone_code_hash=str(getattr(sent, "phone_code_hash", "") or ""),
                api_id=effective_id,
                api_hash=effective_hash,
                code_type=_type_name(getattr(sent, "type", None)),
                timeout_seconds=_int_or_none(getattr(sent, "timeout", None)),
                next_code_type=_type_name(getattr(sent, "next_type", None)),
                target_account_id=target_account_id,
                compat_primary=compat_primary,
            )
            if not pending.phone_code_hash:
                await self._safe_disconnect(client)
                raise TelegramAuthError(
                    "telegram_error",
                    "Telegram did not return a login challenge.",
                    "Try again in a moment.",
                    http_status=502,
                )
            self._pending = pending
            logger.info("Telegram login code requested (phone=%s)", masked)
            return AuthStartResult(
                phone_masked=masked,
                code_type=pending.code_type,
                timeout_seconds=pending.timeout_seconds,
                next_code_type=pending.next_code_type,
                target_account_id=target_account_id,
            )

    async def verify_code(self, code: str) -> AuthVerifyResult:
        async with self._lock:
            pending = self._require_pending()
            cleaned = code.strip()
            if not cleaned:
                raise TelegramAuthError(
                    "code_empty",
                    "Enter the login code Telegram sent you.",
                    "The code is usually 5 digits and arrives in the Telegram app.",
                )
            if len(cleaned) > 16:
                raise TelegramAuthError(
                    "code_invalid",
                    "The login code is too long.",
                    "Check the code Telegram sent and try again.",
                )
            try:
                await pending.client.sign_in(
                    phone=pending.phone,
                    code=cleaned,
                    phone_code_hash=pending.phone_code_hash,
                )
            except errors.SessionPasswordNeededError:
                pending.password_required = True
                logger.info(
                    "Telegram two-step verification required (phone=%s)",
                    pending.phone_masked,
                )
                return AuthVerifyResult(status="password_required")
            except Exception as error:
                raise _map_error(error) from error
            return await self._complete(pending)

    async def verify_password(self, password: str) -> AuthVerifyResult:
        async with self._lock:
            pending = self._require_pending()
            if not pending.password_required:
                raise TelegramAuthError(
                    "password_not_required",
                    "No two-step verification is pending.",
                    "Enter the login code first.",
                )
            if not password:
                raise TelegramAuthError(
                    "password_empty",
                    "Enter your Telegram two-step verification password.",
                    "This is the password you set in Telegram, not your phone code.",
                )
            if len(password) > 256:
                raise TelegramAuthError(
                    "password_invalid",
                    "The two-step verification password is too long.",
                    "Check the password and try again.",
                )
            try:
                await pending.client.sign_in(password=password)
            except Exception as error:
                raise _map_error(error) from error
            return await self._complete(pending)

    async def cancel_auth(self) -> None:
        async with self._lock:
            await self._discard_pending()

    # ------------------------------------------------------------ account actions

    async def verify_account(self, account_id: int | None = None) -> AccountStatus:
        """Reconnect a stored session and confirm it still works with Telegram."""

        async with self._lock:
            stored = self._credentials.load()
            if stored is None:
                raise TelegramAuthError(
                    "credentials_missing",
                    "Saved Telegram API credentials are missing.",
                    "Configure the API ID and API hash again, then sign in.",
                    http_status=409,
                )

            async with self._session_factory() as session:
                account = await self._load_account_for_operation(session, account_id)
                session_file = self._account_session_file(account)
                store = self._session_store_for_file(session_file)
                session_string = store.load() if store is not None else None
                if not session_string:
                    if (
                        account.is_authorized
                        or account.connection_status == ConnectionStatus.CONNECTED.value
                    ):
                        account.is_authorized = False
                        account.connection_status = ConnectionStatus.ATTENTION.value
                        await session.commit()
                    raise TelegramAuthError(
                        "not_connected",
                        "No Telegram account is connected.",
                        "Sign in with your phone number.",
                        http_status=409,
                    )
                resolved_id = account.id

            try:
                client = await self._connect(session_string, *stored)
                try:
                    if not await client.is_user_authorized():
                        raise TelegramAuthError(
                            "session_revoked",
                            "Telegram no longer accepts this session.",
                            "Sign in again with your phone number.",
                            http_status=401,
                        )
                    user = await client.get_me()
                    if user is None:
                        raise TelegramAuthError(
                            "session_revoked",
                            "Telegram did not return the account profile.",
                            "Sign in again with your phone number.",
                            http_status=401,
                        )
                finally:
                    await self._safe_disconnect(client)
            except TelegramAuthError:
                await self._mark_account_unauthorized(resolved_id, attention=True)
                raise
            except Exception as error:
                mapped = _map_error(error)
                if mapped.code in {"session_revoked", "account_unavailable", "session_conflict"}:
                    await self._mark_account_unauthorized(resolved_id, attention=True)
                raise mapped from error

            snapshot = await self._update_verified_profile(resolved_id, user)
            logger.info(
                "Telegram account verified (account_id=%s, user_id=%s)",
                resolved_id,
                snapshot.telegram_user_id,
            )
            return AccountStatus(True, snapshot, True)

    async def logout(self, account_id: int | None = None) -> AccountStatus:
        """Disconnect one account (or the V1 primary) without removing its data."""

        async with self._lock:
            if account_id is None or (
                self._pending is not None
                and self._pending.target_account_id == account_id
            ):
                await self._discard_pending()

            async with self._session_factory() as session:
                if account_id is None:
                    account = await self._primary_account(session)
                    if account is None:
                        logger.info("Telegram account disconnected")
                        return AccountStatus(False, None, self._credentials.exists())
                else:
                    account = await self._load_account_for_operation(session, account_id)
                resolved_id = account.id
                session_file = self._account_session_file(account)

            stored: tuple[int, str] | None = None
            try:
                stored = self._credentials.load()
            except SecretStorageError:
                logger.warning("Stored Telegram credentials could not be read during logout")

            await self._revoke_session_quietly(session_file, stored)

            store = self._session_store_for_file(session_file)
            if store is not None:
                try:
                    store.delete()
                except SecretStorageError:
                    logger.warning("Could not remove an encrypted Telegram session file")

            async with self._session_factory() as session:
                account = await session.get(TelegramAccount, resolved_id)
                if account is None:
                    raise TelegramAuthError(
                        "account_not_found",
                        "Telegram account was not found.",
                        "Refresh the account list and try again.",
                        http_status=404,
                    )
                account.is_authorized = False
                account.connection_status = ConnectionStatus.DISCONNECTED.value
                account.session_file = None
                await session.commit()
                snapshot = self._snapshot(account)

            logger.info("Telegram account disconnected (account_id=%s)", resolved_id)
            return AccountStatus(False, snapshot, self._credentials.exists())

    async def remove_account(self, account_id: int) -> AccountSnapshot:
        """Soft-remove an account: revoke/delete its session, keep owned data."""

        async with self._lock:
            async with self._session_factory() as session:
                account = await self._load_account_for_operation(
                    session,
                    account_id,
                    allow_removed=True,
                )
                resolved_id = account.id
                session_file = self._account_session_file(account)
                if account.removed_at is not None:
                    return self._snapshot(account)

            if self._pending is not None and self._pending.target_account_id == resolved_id:
                await self._discard_pending()

            stored: tuple[int, str] | None = None
            try:
                stored = self._credentials.load()
            except SecretStorageError:
                logger.warning("Stored Telegram credentials could not be read during removal")

            await self._revoke_session_quietly(session_file, stored)
            store = self._session_store_for_file(session_file)
            if store is not None:
                try:
                    store.delete()
                except SecretStorageError:
                    logger.warning("Could not remove an encrypted Telegram session file")

            async with self._session_factory() as session:
                account = await session.get(TelegramAccount, resolved_id)
                if account is None:
                    raise TelegramAuthError(
                        "account_not_found",
                        "Telegram account was not found.",
                        "Refresh the account list and try again.",
                        http_status=404,
                    )
                account.is_authorized = False
                account.connection_status = ConnectionStatus.REMOVED.value
                account.removed_at = datetime.now(timezone.utc)
                account.session_file = None
                await session.commit()
                snapshot = self._snapshot(account)

            logger.info("Telegram account removed (account_id=%s)", resolved_id)
            return snapshot

    async def is_account_connected(self, account_id: int | None = None) -> bool:
        """Return whether one account currently has a usable local session.

        No network I/O is performed. Missing session files reconcile the stored
        status just like the account list does.
        """

        async with self._lock:
            async with self._session_factory() as session:
                if account_id is None:
                    account = await self._primary_account(session)
                else:
                    account = await session.get(TelegramAccount, account_id)
                if account is None:
                    return False
                changed = self._reconcile_account(account)
                if changed:
                    await session.commit()
                return self._is_connected(account)

    async def open_background_client(self, account_id: int | None = None) -> Any:
        """Connect one Telethon client for queue work; caller must disconnect.

        With no explicit ``account_id`` the V1-compatible primary account is
        used until account-scoped queues are introduced in a later slice.
        """

        async with self._session_factory() as session:
            account = await self._load_account_for_operation(session, account_id)
            session_file = self._account_session_file(account)
            authorized = bool(account.is_authorized)
        if not authorized:
            raise TelegramAuthError(
                "not_connected",
                "No Telegram account is connected.",
                "Sign in with your phone number.",
                http_status=409,
            )
        store = self._session_store_for_file(session_file)
        session_string = store.load() if store is not None else None
        if not session_string:
            raise TelegramAuthError(
                "not_connected",
                "No Telegram account is connected.",
                "Sign in with your phone number.",
                http_status=409,
            )
        stored = self._credentials.load()
        if stored is None:
            raise TelegramAuthError(
                "credentials_missing",
                "Saved Telegram API credentials are missing.",
                "Configure the API ID and API hash again, then sign in.",
                http_status=409,
            )
        try:
            return await self._connect(session_string, *stored)
        except TelegramAuthError:
            raise
        except SecretStorageError:
            raise
        except Exception as error:
            raise _map_error(error) from error

    async def mark_unauthorized(self, account_id: int | None = None) -> None:
        """Mark an account unauthorized after Telegram rejects its session."""

        async with self._lock:
            await self._mark_account_unauthorized(account_id, attention=True)

    async def shutdown(self) -> None:
        async with self._lock:
            await self._discard_pending()

    # ------------------------------------------------------------ internal helpers

    def _session_store_for_file(self, session_file: str | None) -> SessionStore | None:
        safe_name = _valid_session_file(session_file)
        if safe_name is None:
            return None
        return SessionStore(self._sessions_dir / safe_name, self._key_store)

    async def _ensure_key_write_allowed(self, session: AsyncSession) -> None:
        """Refuse to create a new key over existing encrypted data."""

        if self._key_store.exists():
            return
        has_files = self._credentials.exists() or (
            self._sessions_dir.is_dir()
            and any(path.is_file() for path in self._sessions_dir.rglob("*"))
        )
        if has_files:
            raise SecretStorageError("Protected key file is missing")
        for model in (QueueItem, CollectedLink):
            encrypted = await session.scalar(
                select(func.count())
                .select_from(model)
                .where(model.invite_url_encrypted.is_not(None))
            )
            if encrypted:
                raise SecretStorageError("Protected key file is missing")

    def _account_session_file(self, account: TelegramAccount) -> str | None:
        safe_name = _valid_session_file(account.session_file)
        if safe_name is not None:
            return safe_name
        if (
            account.id is None
            or account.account_kind != AccountKind.TELEGRAM.value
            or account.removed_at is not None
        ):
            return None
        # V1 and early V2 rows may not have recorded the default filename while
        # the encrypted legacy session file still exists on disk.
        return _default_session_file(account.id)

    def _account_session_store(self, account: TelegramAccount) -> SessionStore | None:
        return self._session_store_for_file(self._account_session_file(account))

    @staticmethod
    def _validate_credentials(api_id: int | None, api_hash: str | None) -> tuple[int, str]:
        if api_id is None or api_hash is None or not str(api_hash).strip():
            raise TelegramAuthError(
                "credentials_missing",
                "Telegram API credentials are required.",
                "Create an application at my.telegram.org and copy its API ID and API hash.",
            )
        cleaned_hash = str(api_hash).strip()
        if api_id <= 0 or api_id > 2_147_483_647 or len(cleaned_hash) > 256:
            raise TelegramAuthError(
                "credentials_invalid",
                "Enter a valid Telegram API ID and API hash.",
                "Both values come from my.telegram.org; the API hash is 32 characters.",
            )
        return int(api_id), cleaned_hash

    async def _primary_account(self, session: AsyncSession) -> TelegramAccount | None:
        result = await session.execute(
            select(TelegramAccount)
            .where(
                TelegramAccount.account_kind == AccountKind.TELEGRAM.value,
                TelegramAccount.removed_at.is_(None),
            )
            .order_by(TelegramAccount.id.asc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    def _reconcile_account(self, account: TelegramAccount) -> bool:
        """Repair persisted state when a local encrypted session file vanished."""

        if account.account_kind == AccountKind.LEGACY_V1.value:
            return False
        if account.removed_at is not None:
            changed = (
                account.is_authorized
                or account.connection_status != ConnectionStatus.REMOVED.value
            )
            account.is_authorized = False
            account.connection_status = ConnectionStatus.REMOVED.value
            return changed
        store = self._account_session_store(account)
        has_session = store is not None and store.exists()
        if account.is_authorized and not has_session:
            account.is_authorized = False
            account.connection_status = ConnectionStatus.ATTENTION.value
            return True
        if account.is_authorized and has_session:
            if account.connection_status != ConnectionStatus.CONNECTED.value:
                account.connection_status = ConnectionStatus.CONNECTED.value
                return True
            return False
        if account.connection_status == ConnectionStatus.CONNECTED.value:
            account.connection_status = ConnectionStatus.ATTENTION.value
            return True
        return False

    def _is_connected(self, account: TelegramAccount) -> bool:
        if account.account_kind != AccountKind.TELEGRAM.value or account.removed_at is not None:
            return False
        if not account.is_authorized:
            return False
        store = self._account_session_store(account)
        return store is not None and store.exists()

    def _snapshot(self, account: TelegramAccount) -> AccountSnapshot:
        def aware(value: datetime | None) -> datetime | None:
            if value is not None and value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc)
            return value

        read_only = account.account_kind == AccountKind.LEGACY_V1.value
        return AccountSnapshot(
            id=account.id,
            telegram_user_id=(
                int(account.telegram_user_id)
                if account.telegram_user_id is not None
                else None
            ),
            username=account.username,
            display_name=account.display_name,
            phone_masked=account.phone_masked,
            connected_at=aware(account.connected_at),
            last_verified_at=aware(account.last_verified_at),
            account_kind=account.account_kind,
            connection_status=account.connection_status,
            removed_at=aware(account.removed_at),
            connected=self._is_connected(account),
            read_only=read_only,
        )

    async def _load_account_for_operation(
        self,
        session: AsyncSession,
        account_id: int | None,
        *,
        allow_removed: bool = False,
    ) -> TelegramAccount:
        if account_id is None:
            account = await self._primary_account(session)
            if account is None:
                raise TelegramAuthError(
                    "not_connected",
                    "No Telegram account is connected.",
                    "Sign in with your phone number.",
                    http_status=409,
                )
        else:
            account = await session.get(TelegramAccount, account_id)
            if account is None:
                raise TelegramAuthError(
                    "account_not_found",
                    "Telegram account was not found.",
                    "Refresh the account list and try again.",
                    http_status=404,
                )
        self._require_connectable_account(account, account_id=account_id, allow_removed=allow_removed)
        return account

    @staticmethod
    def _require_connectable_account(
        account: TelegramAccount | None,
        *,
        account_id: int | None,
        allow_removed: bool = False,
    ) -> None:
        if account is None:
            raise TelegramAuthError(
                "account_not_found",
                "Telegram account was not found.",
                "Refresh the account list and try again.",
                http_status=404,
            )
        if account.account_kind != AccountKind.TELEGRAM.value:
            raise TelegramAuthError(
                "legacy_account_read_only",
                "Legacy V1 data is read-only and cannot be connected.",
                "Add a Telegram account sign-in to process new links.",
                http_status=409,
            )
        if account.removed_at is not None and not allow_removed:
            raise TelegramAuthError(
                "account_unavailable",
                "This Telegram account was removed.",
                "Sign in again to add this Telegram account back.",
                http_status=409,
            )

    async def _connect(self, session_string: str, api_id: int, api_hash: str) -> Any:
        client = self._client_factory(session_string, api_id, api_hash)
        try:
            await client.connect()
        except Exception:
            await self._safe_disconnect(client)
            raise
        return client

    async def _complete(self, pending: _PendingLogin) -> AuthVerifyResult:
        try:
            user = await pending.client.get_me()
            if user is None:
                raise TelegramAuthError(
                    "auth_failed",
                    "Telegram signed in but did not return the account profile.",
                    "Try again in a moment.",
                    http_status=502,
                )
            session_string = pending.client.session.save()
            if not isinstance(session_string, str) or not session_string:
                raise TelegramAuthError(
                    "session_error",
                    "Telegram did not provide a reusable session.",
                    "Sign in again.",
                    http_status=502,
                )
            snapshot = await self._store_logged_in_account(
                user=user,
                phone_masked=pending.phone_masked,
                session_string=session_string,
                api_id=pending.api_id,
                api_hash=pending.api_hash,
                target_account_id=pending.target_account_id,
                compat_primary=pending.compat_primary,
            )
        except TelegramAuthError:
            raise
        except SecretStorageError as error:
            raise _map_error(error) from error
        except Exception as error:
            raise _map_error(error) from error
        finally:
            await self._safe_disconnect(pending.client)
            self._pending = None

        logger.info(
            "Telegram account connected (account_id=%s, user_id=%s, username=%s)",
            snapshot.id,
            snapshot.telegram_user_id,
            snapshot.username or "none",
        )
        return AuthVerifyResult(status="connected", account=snapshot)

    async def _store_logged_in_account(
        self,
        *,
        user: Any,
        phone_masked: str | None,
        session_string: str,
        api_id: int,
        api_hash: str,
        target_account_id: int | None,
        compat_primary: bool,
    ) -> AccountSnapshot:
        user_id = int(getattr(user, "id"))
        async with self._session_factory() as session:
            found = (
                await session.execute(
                    select(TelegramAccount).where(
                        TelegramAccount.telegram_user_id == user_id
                    )
                )
            ).scalar_one_or_none()

            created = False
            if compat_primary:
                account = await self._primary_account(session)
                if account is None:
                    if found is not None and found.account_kind == AccountKind.TELEGRAM.value:
                        account = found
                    else:
                        account = TelegramAccount(account_kind=AccountKind.TELEGRAM.value)
                        session.add(account)
                        created = True
                elif found is not None and found.id != account.id:
                    raise TelegramAuthError(
                        "account_conflict",
                        "Another local account already uses this Telegram account.",
                        "Refresh accounts and connect the existing account instead.",
                        http_status=409,
                    )
            elif target_account_id is not None:
                account = await session.get(TelegramAccount, target_account_id)
                self._require_connectable_account(account, account_id=target_account_id)
                assert account is not None
                if account.telegram_user_id is not None and account.telegram_user_id != user_id:
                    raise TelegramAuthError(
                        "account_mismatch",
                        "This sign-in belongs to a different Telegram account.",
                        "Start the sign-in again for the selected account.",
                        http_status=409,
                    )
                if found is not None and found.id != account.id:
                    raise TelegramAuthError(
                        "account_conflict",
                        "Another local account already uses this Telegram account.",
                        "Refresh accounts and connect the existing account instead.",
                        http_status=409,
                    )
            else:
                if found is not None and found.account_kind == AccountKind.TELEGRAM.value:
                    account = found
                else:
                    account = TelegramAccount(account_kind=AccountKind.TELEGRAM.value)
                    session.add(account)
                    created = True

            if account.id is None:
                await session.flush()
                created = True

            session_file = self._account_session_file(account) or _default_session_file(
                account.id
            )
            store = SessionStore(self._sessions_dir / session_file, self._key_store)
            had_file = store.exists()
            now = datetime.now(timezone.utc)
            was_removed = account.removed_at is not None
            if account.connected_at is None or was_removed:
                account.connected_at = now
            account.telegram_user_id = user_id
            account.username = getattr(user, "username", None) or None
            account.display_name = _display_name(user)
            account.phone_masked = (
                phone_masked
                or account.phone_masked
                or mask_phone(getattr(user, "phone", None))
            )
            account.session_file = session_file
            account.is_authorized = True
            account.account_kind = AccountKind.TELEGRAM.value
            account.connection_status = ConnectionStatus.CONNECTED.value
            account.removed_at = None
            account.last_verified_at = now

            try:
                await self._ensure_key_write_allowed(session)
                store.save(session_string)
                self._credentials.save(api_id, api_hash)
                await session.commit()
            except Exception:
                await session.rollback()
                if created or not had_file:
                    try:
                        store.delete()
                    except SecretStorageError:
                        logger.warning("Could not remove a partially written Telegram session file")
                raise
            return self._snapshot(account)

    async def _update_verified_profile(
        self,
        account_id: int,
        user: Any,
    ) -> AccountSnapshot:
        async with self._session_factory() as session:
            account = await session.get(TelegramAccount, account_id)
            if account is None or account.account_kind != AccountKind.TELEGRAM.value:
                raise TelegramAuthError(
                    "account_not_found",
                    "Telegram account was not found.",
                    "Refresh the account list and try again.",
                    http_status=404,
                )
            now = datetime.now(timezone.utc)
            if account.connected_at is None:
                account.connected_at = now
            account.telegram_user_id = int(getattr(user, "id"))
            account.username = getattr(user, "username", None) or None
            account.display_name = _display_name(user)
            account.phone_masked = account.phone_masked or mask_phone(
                getattr(user, "phone", None)
            )
            account.is_authorized = True
            account.connection_status = ConnectionStatus.CONNECTED.value
            account.removed_at = None
            account.last_verified_at = now
            await session.commit()
            return self._snapshot(account)

    async def _mark_account_unauthorized(
        self,
        account_id: int | None = None,
        *,
        attention: bool = True,
    ) -> None:
        async with self._session_factory() as session:
            if account_id is None:
                account = await self._primary_account(session)
            else:
                account = await session.get(TelegramAccount, account_id)
            if account is None or account.account_kind != AccountKind.TELEGRAM.value:
                return
            if account.removed_at is not None:
                return
            account.is_authorized = False
            account.connection_status = (
                ConnectionStatus.ATTENTION.value
                if attention
                else ConnectionStatus.DISCONNECTED.value
            )
            await session.commit()

    async def _revoke_session_quietly(
        self,
        session_file: str | None,
        credentials: tuple[int, str] | None,
    ) -> None:
        store = self._session_store_for_file(session_file)
        if store is None or credentials is None:
            return
        try:
            session_string = store.load()
        except SecretStorageError:
            logger.warning("Stored Telegram session could not be read during logout")
            return
        if not session_string:
            return
        try:
            client = await self._connect(session_string, *credentials)
            try:
                await client.log_out()
            except Exception as error:
                logger.warning(
                    "Telegram logout request failed (%s)",
                    _safe_error_name(error),
                )
            finally:
                await self._safe_disconnect(client)
        except Exception as error:
            logger.warning(
                "Could not reach Telegram to revoke the session (%s)",
                _safe_error_name(error),
            )

    def _require_pending(self) -> _PendingLogin:
        if self._pending is None:
            raise TelegramAuthError(
                "no_pending_login",
                "Start the Telegram sign-in again.",
                "Enter your phone number to request a new code.",
                http_status=409,
            )
        return self._pending

    async def _discard_pending(self) -> None:
        pending = self._pending
        self._pending = None
        if pending is not None:
            await self._safe_disconnect(pending.client)

    @staticmethod
    async def _safe_disconnect(client: Any) -> None:
        try:
            await client.disconnect()
        except Exception as error:
            logger.warning("Telegram client disconnect failed (%s)", _safe_error_name(error))
