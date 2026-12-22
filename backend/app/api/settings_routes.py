"""Authenticated local endpoints for application preferences."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status

from app.schemas.settings import AppSettingsPayload
from app.services.settings_service import SettingsService

router = APIRouter(tags=["settings"])


def _service(request: Request) -> SettingsService:
    service = getattr(request.app.state, "settings_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "backend_unavailable",
                "message": "The local settings service is not ready.",
                "hint": "Wait for the local service to finish starting, then retry.",
                "retry_after": None,
            },
        )
    return service


@router.get("/settings", response_model=AppSettingsPayload)
async def get_settings(request: Request) -> AppSettingsPayload:
    """Return local theme and notification preferences."""

    service = _service(request)
    try:
        return await service.get_settings()
    except Exception as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "internal_error",
                "message": "The local service could not read settings.",
                "hint": "Open the logs folder for details, then retry.",
                "retry_after": None,
            },
        ) from error


@router.put("/settings", response_model=AppSettingsPayload)
async def update_settings(
    payload: AppSettingsPayload,
    request: Request,
) -> AppSettingsPayload:
    """Persist local theme and notification preferences."""

    service = _service(request)
    try:
        return await service.update_settings(payload)
    except Exception as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "internal_error",
                "message": "The local service could not save settings.",
                "hint": "Open the logs folder for details, then retry.",
                "retry_after": None,
            },
        ) from error
