"""Authenticated local endpoints for Telegram sign-in and account state."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status

from app.schemas.telegram import (
    AuthStartRequest,
    AuthStartResponse,
    AuthVerifyCodeRequest,
    AuthVerifyPasswordRequest,
    AuthVerifyResponse,
    TelegramAccountInfo,
    TelegramAccountResponse,
    TelegramActionResponse,
    TelegramCredentialsStatus,
    TelegramCredentialsUpdate,
)
from app.services.session_crypto import SecretStorageError
from app.services.telegram_auth_service import (
    AccountSnapshot,
    AccountStatus,
    TelegramAuthError,
    TelegramAuthService,
)

logger = logging.getLogger("telejoin.telegram")
router = APIRouter(prefix="/telegram", tags=["telegram"])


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
        logger.error("Telegram operation failed (%s)", type(error).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "internal_error",
                "message": "The local service could not complete the Telegram request.",
                "hint": "Open the logs folder for details, then retry.",
                "retry_after": None,
            },
        ) from error


def _account_info(snapshot: AccountSnapshot | None) -> TelegramAccountInfo | None:
    if snapshot is None:
        return None
    return TelegramAccountInfo(
        telegram_user_id=snapshot.telegram_user_id or 0,
        username=snapshot.username,
        display_name=snapshot.display_name,
        phone_masked=snapshot.phone_masked,
        connected_at=snapshot.connected_at,
        last_verified_at=snapshot.last_verified_at,
    )


def _status_response(result: AccountStatus) -> TelegramAccountResponse:
    return TelegramAccountResponse(
        connected=result.connected,
        account=_account_info(result.account),
        credentials_saved=result.credentials_saved,
    )


@router.get("/credentials", response_model=TelegramCredentialsStatus)
async def get_credentials(request: Request) -> TelegramCredentialsStatus:
    """Report whether application-level Telegram credentials are configured."""

    service = _service(request)
    return TelegramCredentialsStatus(configured=service.credentials_configured())


@router.put("/credentials", response_model=TelegramCredentialsStatus)
async def save_credentials(
    payload: TelegramCredentialsUpdate,
    request: Request,
) -> TelegramCredentialsStatus:
    """Validate and encrypt application-level Telegram API credentials."""

    service = _service(request)
    configured = await _run(
        service.save_credentials(
            api_id=payload.api_id,
            api_hash=payload.api_hash.get_secret_value(),
        )
    )
    return TelegramCredentialsStatus(configured=configured)


@router.delete("/credentials", response_model=TelegramCredentialsStatus)
async def delete_credentials(request: Request) -> TelegramCredentialsStatus:
    """Remove app credentials when no saved Telegram account needs them."""

    service = _service(request)
    configured = await _run(service.delete_credentials())
    return TelegramCredentialsStatus(configured=configured)


@router.get("/account", response_model=TelegramAccountResponse)
async def get_account(request: Request) -> TelegramAccountResponse:
    """Return the saved account state without contacting Telegram."""

    service = _service(request)
    return _status_response(await _run(service.get_status()))


@router.post("/account/verify", response_model=TelegramAccountResponse)
async def verify_account(request: Request) -> TelegramAccountResponse:
    """Reconnect with the stored session and confirm it still works."""

    service = _service(request)
    return _status_response(await _run(service.verify_account()))


@router.post(
    "/auth/start",
    response_model=AuthStartResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_auth(payload: AuthStartRequest, request: Request) -> AuthStartResponse:
    """Request a Telegram login code for the supplied phone number."""

    service = _service(request)
    api_hash = payload.api_hash.get_secret_value() if payload.api_hash is not None else None
    result = await _run(
        service.start_auth(api_id=payload.api_id, api_hash=api_hash, phone=payload.phone)
    )
    return AuthStartResponse(
        phone_masked=result.phone_masked,
        code_type=result.code_type,
        timeout_seconds=result.timeout_seconds,
        next_code_type=result.next_code_type,
    )


@router.post("/auth/verify-code", response_model=AuthVerifyResponse)
async def verify_code(payload: AuthVerifyCodeRequest, request: Request) -> AuthVerifyResponse:
    """Complete phone sign-in with the code Telegram sent."""

    service = _service(request)
    result = await _run(service.verify_code(payload.code))
    return AuthVerifyResponse(
        status=result.status,  # type: ignore[arg-type]
        account=_account_info(result.account),
    )


@router.post("/auth/verify-password", response_model=AuthVerifyResponse)
async def verify_password(
    payload: AuthVerifyPasswordRequest,
    request: Request,
) -> AuthVerifyResponse:
    """Complete two-step verification with the account password."""

    service = _service(request)
    result = await _run(service.verify_password(payload.password.get_secret_value()))
    return AuthVerifyResponse(
        status=result.status,  # type: ignore[arg-type]
        account=_account_info(result.account),
    )


@router.post("/auth/cancel", response_model=TelegramActionResponse)
async def cancel_auth(request: Request) -> TelegramActionResponse:
    """Discard an in-progress login and disconnect its temporary client."""

    service = _service(request)
    await _run(service.cancel_auth())
    return TelegramActionResponse(status="cancelled")


@router.post("/logout", response_model=TelegramActionResponse)
async def logout(request: Request) -> TelegramActionResponse:
    """Revoke the Telegram session and delete the local encrypted copy."""

    service = _service(request)
    await _run(service.logout())
    return TelegramActionResponse(status="disconnected")
