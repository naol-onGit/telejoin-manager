"""Local API routes.

The API is only reachable through Electron main on loopback and requires the
per-launch token on every request. Interactive API documentation is disabled
in ``app.main.create_app``.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app import __version__
from app.api.accounts_routes import router as accounts_router
from app.api.dashboard_routes import router as dashboard_router
from app.api.deps import require_local_token
from app.api.links_routes import router as links_router
from app.api.queue_routes import router as queue_router
from app.api.settings_routes import router as settings_router
from app.api.telegram_routes import router as telegram_router
from app.database import check_database_connection
from app.schemas.health import DatabaseHealth, HealthResponse, ShutdownResponse

api_router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_local_token)])
api_router.include_router(telegram_router)
api_router.include_router(accounts_router)
api_router.include_router(links_router)
api_router.include_router(queue_router)
api_router.include_router(dashboard_router)
api_router.include_router(settings_router)


@api_router.get("/health", response_model=HealthResponse)
async def get_health(request: Request, response: Response) -> HealthResponse:
    """Report backend and database health for Electron's readiness check."""

    state = request.app.state
    database_ok = await check_database_connection(state.engine)
    if not database_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(
        status="ok" if database_ok else "degraded",
        version=__version__,
        uptime_seconds=round(max(0.0, time.monotonic() - state.started_at), 3),
        database=DatabaseHealth(
            status="ok" if database_ok else "unavailable",
            schema_revision=state.schema_revision,
        ),
    )


@api_router.post(
    "/system/shutdown",
    response_model=ShutdownResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def request_shutdown(request: Request) -> ShutdownResponse:
    """Ask the backend to stop gracefully after the current work settles."""

    shutdown_event = getattr(request.app.state, "shutdown_event", None)
    if shutdown_event is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Backend is not ready",
        )
    shutdown_event.set()
    return ShutdownResponse()
