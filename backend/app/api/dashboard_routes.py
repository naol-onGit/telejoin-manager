"""Authenticated local endpoints for dashboard analytics."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status

from app.api.account_resolution import resolve_v1_account_id
from app.schemas.dashboard import DashboardResponse
from app.schemas.queue import HistoryEventResponse, QueueCountsResponse, QueueInfoResponse
from app.services.account_scope import AccountScopeError
from app.services.queue_service import DashboardStats, QueueError, QueueService
from app.services.session_crypto import SecretStorageError

router = APIRouter(tags=["dashboard"])


def _service(request: Request) -> QueueService:
    service = getattr(request.app.state, "queue_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "backend_unavailable",
                "message": "The local queue service is not ready.",
                "hint": "Wait for the local service to finish starting, then retry.",
                "retry_after": None,
            },
        )
    return service


def _response(stats: DashboardStats) -> DashboardResponse:
    return DashboardResponse(
        queue=QueueInfoResponse(**asdict(stats.queue)) if stats.queue is not None else None,
        counts=QueueCountsResponse(**stats.counts),
        total=stats.total,
        finished=stats.finished,
        successful=stats.successful,
        success_rate=stats.success_rate,
        needs_attention=stats.needs_attention,
        pending=stats.pending,
        processed_last_7_days=stats.processed_last_7_days,
        joined_last_7_days=stats.joined_last_7_days,
        history_total=stats.history_total,
        events_last_7_days=stats.events_last_7_days,
        last_activity_at=stats.last_activity_at,
        recent_events=[HistoryEventResponse(**asdict(event)) for event in stats.recent_events],
    )


async def _dashboard(
    request: Request,
    account_id: int | None,
) -> DashboardResponse:
    service = _service(request)
    try:
        stats = await service.dashboard_stats(account_id=account_id)
    except (QueueError, AccountScopeError) as error:
        raise HTTPException(
            status_code=error.http_status,
            detail={
                "code": error.code,
                "message": error.message,
                "hint": error.hint,
                "retry_after": error.retry_after,
            },
        ) from error
    except SecretStorageError as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "storage_error",
                "message": "Local secure storage failed.",
                "hint": "Check that the data folder is writable and its key file is intact, then retry.",
                "retry_after": None,
            },
        ) from error
    except Exception as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "internal_error",
                "message": "The local service could not build dashboard analytics.",
                "hint": "Open the logs folder for details, then retry.",
                "retry_after": None,
            },
        ) from error
    return _response(stats)


@router.get("/dashboard", response_model=DashboardResponse)
async def get_dashboard(request: Request) -> DashboardResponse:
    """Return V1-compatible queue, activity, and recent-history analytics."""

    account_id = await resolve_v1_account_id(request)
    return await _dashboard(request, account_id)


@router.get(
    "/accounts/{account_id}/dashboard",
    response_model=DashboardResponse,
)
async def get_account_dashboard(
    account_id: int,
    request: Request,
) -> DashboardResponse:
    """Return one account's queue, activity, and recent-history analytics."""

    return await _dashboard(request, account_id)
