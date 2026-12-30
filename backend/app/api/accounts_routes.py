"""Authenticated endpoints for V2 multi-account lifecycle and sign-in."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status

from app.schemas.telegram import (
    AccountAuthStartRequest,
    AccountAuthStartResponse,
    AccountAuthVerifyResponse,
    AuthVerifyCodeRequest,
    AuthVerifyPasswordRequest,
    TelegramAccountEnvelope,
    TelegramAccountRecord,
    TelegramAccountsResponse,
    TelegramActionResponse,
)
from app.services.session_crypto import SecretStorageError
from app.services.telegram_auth_service import (
    AccountSnapshot,
    TelegramAuthError,
    TelegramAuthService,
)

logger = logging.getLogger("telejoin.telegram")
router = APIRouter(prefix="/accounts", tags=["accounts"])


def _service(request: Request) -> TelegramAuthService:
    service = getattr(request.app.state, "telegram_auth", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "backend_unavailable",
                "message": "The local Telegram service is not ready.",
                "hint": "Wait for the local service to finish starting, then retry.",
                "retry_after": None,
            },
        )
    return service


def _http_error(error: TelegramAuthError) -> HTTPException:
    return HTTPException(
        status_code=error.http_status,
        detail={
            "code": error.code,
            "message": error.message,
            "hint": error.hint,
            "retry_after": error.retry_after,
        },
    )


async def _run(operation: Any) -> Any:
    try:
        return await operation
    except TelegramAuthError as error:
        raise _http_error(error) from error
    except SecretStorageError as error:
        logger.error("Protected Telegram storage failed (%s)", type(error).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "storage_error",
                "message": "Local secure storage failed.",
                "hint": "Check that the data folder is writable, then retry.",
                "retry_after": None,
            },
        ) from error
    except Exception as error:
        logger.error("Telegram account operation failed (%s)", type(error).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "internal_error",
                "message": "The local service could not complete the Telegram request.",
                "hint": "Open the logs folder for details, then retry.",
                "retry_after": None,
            },
        ) from error


def _account_record(snapshot: AccountSnapshot) -> TelegramAccountRecord:
    return TelegramAccountRecord(
        id=int(snapshot.id or 0),
        account_kind=snapshot.account_kind,  # type: ignore[arg-type]
        connection_status=snapshot.connection_status,  # type: ignore[arg-type]
        connected=snapshot.connected,
        read_only=snapshot.read_only,
        telegram_user_id=snapshot.telegram_user_id,
        username=snapshot.username,
        display_name=snapshot.display_name,
        phone_masked=snapshot.phone_masked,
        connected_at=snapshot.connected_at,
        last_verified_at=snapshot.last_verified_at,
        removed_at=snapshot.removed_at,
    )


@router.get("", response_model=TelegramAccountsResponse)
async def list_accounts(request: Request) -> TelegramAccountsResponse:
    """List saved accounts without contacting Telegram."""

    service = _service(request)
    accounts = await _run(service.list_accounts())
    return TelegramAccountsResponse(
        accounts=[_account_record(account) for account in accounts]
    )


@router.post(
    "/auth/start",
    response_model=AccountAuthStartResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_account_auth(
    payload: AccountAuthStartRequest,
    request: Request,
) -> AccountAuthStartResponse:
    """Request a login code using saved application-level API credentials."""

    service = _service(request)
    result = await _run(
        service.start_account_auth(phone=payload.phone, account_id=payload.account_id)
    )
    return AccountAuthStartResponse(
        phone_masked=result.phone_masked,
        code_type=result.code_type,
        timeout_seconds=result.timeout_seconds,
        next_code_type=result.next_code_type,
        target_account_id=result.target_account_id,
    )


@router.post("/auth/verify-code", response_model=AccountAuthVerifyResponse)
async def verify_account_code(
    payload: AuthVerifyCodeRequest,
    request: Request,
) -> AccountAuthVerifyResponse:
    """Complete account sign-in with the phone code Telegram sent."""

    service = _service(request)
    result = await _run(service.verify_code(payload.code))
    return AccountAuthVerifyResponse(
        status=result.status,  # type: ignore[arg-type]
        account=_account_record(result.account) if result.account is not None else None,
    )


@router.post("/auth/verify-password", response_model=AccountAuthVerifyResponse)
async def verify_account_password(
    payload: AuthVerifyPasswordRequest,
    request: Request,
) -> AccountAuthVerifyResponse:
    """Complete account sign-in with its two-step verification password."""

    service = _service(request)
    result = await _run(service.verify_password(payload.password.get_secret_value()))
    return AccountAuthVerifyResponse(
        status=result.status,  # type: ignore[arg-type]
        account=_account_record(result.account) if result.account is not None else None,
    )


@router.post("/auth/cancel", response_model=TelegramActionResponse)
async def cancel_account_auth(request: Request) -> TelegramActionResponse:
    """Discard any in-progress sign-in and disconnect its temporary client."""

    service = _service(request)
    await _run(service.cancel_auth())
    return TelegramActionResponse(status="cancelled")


@router.post("/{account_id}/verify", response_model=TelegramAccountEnvelope)
async def verify_account(account_id: int, request: Request) -> TelegramAccountEnvelope:
    """Reconnect a saved account session and refresh its profile."""

    service = _service(request)
    result = await _run(service.verify_account(account_id))
    if result.account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "account_not_found",
                "message": "Telegram account was not found.",
                "hint": "Refresh the account list and try again.",
                "retry_after": None,
            },
        )
    return TelegramAccountEnvelope(account=_account_record(result.account))


@router.post("/{account_id}/disconnect", response_model=TelegramAccountEnvelope)
async def disconnect_account(account_id: int, request: Request) -> TelegramAccountEnvelope:
    """Revoke and remove this account's session while retaining its data."""

    service = _service(request)
    result = await _run(service.logout(account_id))
    if result.account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "account_not_found",
                "message": "Telegram account was not found.",
                "hint": "Refresh the account list and try again.",
                "retry_after": None,
            },
        )
    return TelegramAccountEnvelope(account=_account_record(result.account))


@router.delete("/{account_id}", response_model=TelegramAccountEnvelope)
async def remove_account(account_id: int, request: Request) -> TelegramAccountEnvelope:
    """Soft-remove an account after revoking and deleting its local session."""

    service = _service(request)
    snapshot = await _run(service.remove_account(account_id))
    return TelegramAccountEnvelope(account=_account_record(snapshot))
