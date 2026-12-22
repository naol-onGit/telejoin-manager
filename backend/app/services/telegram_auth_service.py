"""Telethon sign-in and account lifecycle for the local backend.

All Telegram traffic goes directly from this computer to Telegram. API hashes,
login codes, 2FA passwords, and session strings never appear in logs or API
responses. After a successful sign-in the Telethon ``StringSession`` is
encrypted with DPAPI-wrapped AES-256-GCM; only a masked phone number and public
profile fields are stored in SQLite.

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
from typing import Any

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from telethon import TelegramClient, errors
from telethon.sessions import StringSession

from app.config import Settings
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
    telegram_user_id: int
    username: str | None
    display_name: str | None
    phone_masked: str | None
    connected_at: datetime | None
    last_verified_at: datetime | None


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


def _snapshot(account: TelegramAccount) -> AccountSnapshot:
    def aware(value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    return AccountSnapshot(
        telegram_user_id=int(account.telegram_user_id or 0),
        username=account.username,
        display_name=account.display_name,
        phone_masked=account.phone_masked,
        connected_at=aware(account.connected_at),
        last_verified_at=aware(account.last_verified_at),
    )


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
    """Single-account Telegram sign-in, verification, and logout."""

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
        self._sessions = SessionStore(settings.sessions_dir / SESSION_FILE_NAME, self._key_store)
        self._credentials = CredentialsStore(
            settings.config_dir / "telegram_credentials.enc",
            self._key_store,
        )
        self._pending: _PendingLogin | None = None
        self._lock = asyncio.Lock()

    async def start_auth(
        self,
        *,
        api_id: int | None,
        api_hash: str | None,
        phone: str,
    ) -> AuthStartResult:
        async with self._lock:
            await self._discard_pending()
            cleaned_phone = _clean_phone(phone)
            masked = mask_phone(cleaned_phone) or "***"

            if api_id is None or api_hash is None or not api_hash.strip():
                stored = self._credentials.load()
                if stored is None:
                    raise TelegramAuthError(
                        "credentials_missing",
                        "Telegram API credentials are required.",
                        "Create an application at my.telegram.org and copy its API ID and API hash.",
                    )
                api_id, api_hash = stored
            api_hash = api_hash.strip()
            if api_id <= 0 or api_id > 2_147_483_647 or len(api_hash) > 256:
                raise TelegramAuthError(
                    "credentials_invalid",
                    "Enter a valid Telegram API ID and API hash.",
                    "Both values come from my.telegram.org; the API hash is 32 characters.",
                )

            try:
                client = await self._connect("", api_id, api_hash)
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
                api_id=api_id,
                api_hash=api_hash,
                code_type=_type_name(getattr(sent, "type", None)),
                timeout_seconds=_int_or_none(getattr(sent, "timeout", None)),
                next_code_type=_type_name(getattr(sent, "next_type", None)),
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

    async def get_status(self) -> AccountStatus:
        credentials_saved = self._credentials.exists()
        async with self._session_factory() as session:
            account = await session.get(TelegramAccount, 1)
            if account is None:
                return AccountStatus(False, None, credentials_saved)

            has_session = self._sessions.exists()
            if not has_session and account.is_authorized:
                account.is_authorized = False
                account.session_file = None
                await session.commit()
            if not account.is_authorized or not has_session:
                return AccountStatus(False, _snapshot(account), credentials_saved)
            return AccountStatus(True, _snapshot(account), credentials_saved)

    async def verify_account(self) -> AccountStatus:
        async with self._lock:
            stored = self._credentials.load()
            if stored is None:
                raise TelegramAuthError(
                    "credentials_missing",
                    "Saved Telegram API credentials are missing.",
                    "Sign in again with your API ID and API hash.",
                    http_status=409,
                )
            session_string = self._sessions.load()
            if not session_string:
                await self._mark_unauthorized()
                raise TelegramAuthError(
                    "not_connected",
                    "No Telegram account is connected.",
                    "Sign in with your phone number.",
                    http_status=409,
                )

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
                await self._mark_unauthorized()
                raise
            except Exception as error:
                mapped = _map_error(error)
                if mapped.code in {"session_revoked", "account_unavailable", "session_conflict"}:
                    await self._mark_unauthorized()
                raise mapped from error

            snapshot = await self._store_account(user, None)
            logger.info("Telegram account verified (user_id=%s)", snapshot.telegram_user_id)
            return AccountStatus(True, snapshot, True)

    async def logout(self) -> AccountStatus:
        async with self._lock:
            await self._discard_pending()

            session_string: str | None = None
            try:
                session_string = self._sessions.load()
            except SecretStorageError:
                logger.warning("Stored Telegram session could not be read during logout")

            stored: tuple[int, str] | None = None
            try:
                stored = self._credentials.load()
            except SecretStorageError:
                logger.warning("Stored Telegram credentials could not be read during logout")

            if session_string and stored is not None:
                try:
                    client = await self._connect(session_string, *stored)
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

            self._sessions.delete()
            await self._clear_account()
            credentials_saved = self._credentials.exists()
            logger.info("Telegram account disconnected")
            return AccountStatus(False, None, credentials_saved)

    async def open_background_client(self) -> Any:
        """Connect one Telethon client from the saved session for queue work.

        The returned client is owned by the caller and must be disconnected.
        Errors are translated into safe :class:`TelegramAuthError` codes.
        """

        session_string = self._sessions.load()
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
                "Sign in again with your API ID and API hash.",
                http_status=409,
            )
        async with self._session_factory() as session:
            account = await session.get(TelegramAccount, 1)
        if account is None or not account.is_authorized:
            raise TelegramAuthError(
                "not_connected",
                "No Telegram account is connected.",
                "Sign in with your phone number.",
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

    async def mark_unauthorized(self) -> None:
        """Mark the saved account unauthorized after Telegram rejects it."""

        async with self._lock:
            await self._mark_unauthorized()

    async def shutdown(self) -> None:
        async with self._lock:
            await self._discard_pending()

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
            self._sessions.save(session_string)
            self._credentials.save(pending.api_id, pending.api_hash)
            snapshot = await self._store_account(user, pending.phone_masked)
        except TelegramAuthError:
            self._discard_session_quietly()
            raise
        except SecretStorageError as error:
            self._discard_session_quietly()
            raise _map_error(error) from error
        except Exception as error:
            self._discard_session_quietly()
            raise _map_error(error) from error
        finally:
            await self._safe_disconnect(pending.client)
            self._pending = None

        logger.info(
            "Telegram account connected (user_id=%s, username=%s)",
            snapshot.telegram_user_id,
            snapshot.username or "none",
        )
        return AuthVerifyResult(status="connected", account=snapshot)

    async def _store_account(
        self,
        user: Any,
        phone_masked: str | None,
    ) -> AccountSnapshot:
        async with self._session_factory() as session:
            account = await session.get(TelegramAccount, 1)
            now = datetime.now(timezone.utc)
            if account is None:
                account = TelegramAccount(id=1)
                session.add(account)
            if account.connected_at is None:
                account.connected_at = now
            account.telegram_user_id = int(getattr(user, "id"))
            account.username = getattr(user, "username", None) or None
            account.display_name = _display_name(user)
            account.phone_masked = phone_masked or account.phone_masked or mask_phone(
                getattr(user, "phone", None)
            )
            account.session_file = SESSION_FILE_NAME
            account.is_authorized = True
            account.last_verified_at = now
            await session.commit()
            return _snapshot(account)

    async def _mark_unauthorized(self) -> None:
        async with self._session_factory() as session:
            account = await session.get(TelegramAccount, 1)
            if account is not None:
                account.is_authorized = False
                await session.commit()

    async def _clear_account(self) -> None:
        async with self._session_factory() as session:
            await session.execute(delete(TelegramAccount).where(TelegramAccount.id == 1))
            await session.commit()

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

    def _discard_session_quietly(self) -> None:
        try:
            self._sessions.delete()
        except SecretStorageError:
            logger.warning("Could not remove a partially written Telegram session file")

    @staticmethod
    async def _safe_disconnect(client: Any) -> None:
        try:
            await client.disconnect()
        except Exception as error:
            logger.warning("Telegram client disconnect failed (%s)", _safe_error_name(error))
