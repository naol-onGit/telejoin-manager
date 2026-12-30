"""Authenticated local endpoints for the link queue and activity history."""

from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, status

from app.schemas.dashboard import (
    ExportFileResponse,
    HistoryExportRequest,
    QueueExportRequest,
)
from app.api.account_resolution import resolve_v1_account_id
from app.schemas.queue import (
    ClearCompletedResponse,
    HistoryEventResponse,
    HistoryListResponse,
    LinkAddResponse,
    LinkAddSummary,
    LinkBatchRequest,
    LinkPreviewResponse,
    LinkPreviewSummary,
    LinkReviewEntry,
    QueueBatchAddResponse,
    QueueBatchEntryResponse,
    QueueBatchPreviewResponse,
    QueueBatchSelectionRequest,
    QueueBatchSummary,
    QueueCountsResponse,
    QueueInfoResponse,
    QueueItemResponse,
    QueueStartRequest,
    QueueStateResponse,
)
from app.services.account_scope import AccountScopeError
from app.services.queue_service import (
    HistoryPage,
    LinkAddResult,
    LinkPreview,
    QueueBatchAddResult,
    QueueBatchEntry,
    QueueBatchPreview,
    QueueError,
    QueueService,
    QueueState,
)
from app.services.session_crypto import SecretStorageError

logger = logging.getLogger("telejoin.queue")
router = APIRouter(tags=["queue"])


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


def _http_error(error: QueueError | AccountScopeError) -> HTTPException:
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
    except (QueueError, AccountScopeError) as error:
        raise _http_error(error) from error
    except SecretStorageError as error:
        logger.error("Protected queue storage failed (%s)", type(error).__name__)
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
        logger.error("Queue operation failed (%s)", type(error).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "internal_error",
                "message": "The local service could not complete the queue request.",
                "hint": "Open the logs folder for details, then retry.",
                "retry_after": None,
            },
        ) from error


def _entry_response(entry: Any) -> LinkReviewEntry:
    return LinkReviewEntry(**asdict(entry))


def _state_response(state: QueueState) -> QueueStateResponse:
    queue = QueueInfoResponse(**asdict(state.queue)) if state.queue is not None else None
    items = [QueueItemResponse(**asdict(item)) for item in state.items]
    counts = QueueCountsResponse(**state.counts)
    return QueueStateResponse(queue=queue, items=items, counts=counts, total=state.total)


def _preview_response(result: LinkPreview) -> LinkPreviewResponse:
    return LinkPreviewResponse(
        entries=[_entry_response(entry) for entry in result.entries],
        summary=LinkPreviewSummary(**result.summary),
    )


def _add_response(result: LinkAddResult) -> LinkAddResponse:
    return LinkAddResponse(
        entries=[_entry_response(entry) for entry in result.entries],
        summary=LinkAddSummary(**result.summary),
        queue=_state_response(result.state),
    )


def _history_response(page: HistoryPage) -> HistoryListResponse:
    return HistoryListResponse(
        events=[HistoryEventResponse(**asdict(event)) for event in page.events],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


def _export_response(export: Any) -> ExportFileResponse:
    return ExportFileResponse(
        filename=export.filename,
        content=export.content,
        row_count=export.row_count,
        truncated=export.truncated,
        includes_plaintext_invites=export.includes_plaintext_invites,
    )


async def _telegram_connected(
    request: Request,
    account_id: int | None = None,
) -> bool:
    auth = getattr(request.app.state, "telegram_auth", None)
    if auth is None:
        return False
    return bool(await auth.is_account_connected(account_id))


def _batch_entry_response(entry: QueueBatchEntry) -> QueueBatchEntryResponse:
    return QueueBatchEntryResponse(**asdict(entry))


def _batch_preview_response(result: QueueBatchPreview) -> QueueBatchPreviewResponse:
    return QueueBatchPreviewResponse(
        entries=[_batch_entry_response(entry) for entry in result.entries],
        summary=QueueBatchSummary(**result.summary),
    )


def _batch_add_response(result: QueueBatchAddResult) -> QueueBatchAddResponse:
    return QueueBatchAddResponse(
        entries=[_batch_entry_response(entry) for entry in result.entries],
        summary=QueueBatchSummary(**result.summary),
        queue=_state_response(result.state),
    )


def _notify_worker(request: Request) -> None:
    worker = getattr(request.app.state, "queue_worker", None)
    if worker is not None:
        worker.notify()


@router.get("/queue", response_model=QueueStateResponse)
async def get_queue(request: Request) -> QueueStateResponse:
    """Return the persistent queue, its items, and status counts."""

    service = _service(request)
    account_id = await resolve_v1_account_id(request)
    return _state_response(await _run(service.get_state(account_id=account_id)))


@router.post("/queue/links/preview", response_model=LinkPreviewResponse)
async def preview_links(payload: LinkBatchRequest, request: Request) -> LinkPreviewResponse:
    """Validate pasted links and detect duplicates without changing the queue."""

    service = _service(request)
    account_id = await resolve_v1_account_id(request)
    return _preview_response(
        await _run(service.preview_links(payload.text, account_id=account_id))
    )


@router.post("/queue/links", response_model=LinkAddResponse)
async def add_links(payload: LinkBatchRequest, request: Request) -> LinkAddResponse:
    """Persist valid, non-duplicate links from a batch of up to 50."""

    service = _service(request)
    account_id = await resolve_v1_account_id(request)
    response = _add_response(
        await _run(service.add_links(payload.text, account_id=account_id))
    )
    _notify_worker(request)
    return response


@router.post("/queue/start", response_model=QueueStateResponse)
async def start_queue(
    request: Request,
    payload: QueueStartRequest | None = None,
) -> QueueStateResponse:
    """Start a queue after explicit confirmation, state checks, and auth check."""

    service = _service(request)
    account_id = await resolve_v1_account_id(request)
    confirmed = payload.confirmed if payload is not None else False

    async def operation() -> QueueState:
        connected = (
            await _telegram_connected(request, account_id) if confirmed else False
        )
        return await service.start(
            telegram_connected=connected,
            confirmed=confirmed,
            account_id=account_id,
        )

    state = await _run(operation())
    _notify_worker(request)
    return _state_response(state)


@router.post("/queue/pause", response_model=QueueStateResponse)
async def pause_queue(request: Request) -> QueueStateResponse:
    """Pause a running queue; the active Telegram call finishes first."""

    service = _service(request)
    account_id = await resolve_v1_account_id(request)
    state = await _run(service.pause(account_id=account_id))
    _notify_worker(request)
    return _state_response(state)


@router.post("/queue/resume", response_model=QueueStateResponse)
async def resume_queue(request: Request) -> QueueStateResponse:
    """Resume a paused queue."""

    service = _service(request)
    account_id = await resolve_v1_account_id(request)

    async def operation() -> QueueState:
        connected = await _telegram_connected(request, account_id)
        return await service.resume(
            telegram_connected=connected,
            account_id=account_id,
        )

    state = await _run(operation())
    _notify_worker(request)
    return _state_response(state)


@router.post("/queue/stop", response_model=QueueStateResponse)
async def stop_queue(request: Request) -> QueueStateResponse:
    """Stop an active queue and keep pending links for a later run."""

    service = _service(request)
    account_id = await resolve_v1_account_id(request)
    state = await _run(service.stop(account_id=account_id))
    _notify_worker(request)
    return _state_response(state)


@router.post("/queue/items/{item_id}/retry", response_model=QueueStateResponse)
async def retry_queue_item(item_id: int, request: Request) -> QueueStateResponse:
    """Return a retryable item to pending."""

    service = _service(request)
    account_id = await resolve_v1_account_id(request)
    state = await _run(service.retry_item(item_id, account_id=account_id))
    _notify_worker(request)
    return _state_response(state)


@router.delete("/queue/items/{item_id}", response_model=QueueStateResponse)
async def remove_queue_item(item_id: int, request: Request) -> QueueStateResponse:
    """Remove one item that is not currently being processed."""

    service = _service(request)
    account_id = await resolve_v1_account_id(request)
    state = await _run(service.remove_item(item_id, account_id=account_id))
    _notify_worker(request)
    return _state_response(state)


@router.post("/queue/clear-completed", response_model=ClearCompletedResponse)
async def clear_completed(request: Request) -> ClearCompletedResponse:
    """Remove finished items from the queue."""

    service = _service(request)
    account_id = await resolve_v1_account_id(request)
    result = await _run(service.clear_completed(account_id=account_id))
    _notify_worker(request)
    return ClearCompletedResponse(
        removed=result.removed,
        state=_state_response(result.state),
    )


@router.get("/history", response_model=HistoryListResponse)
async def list_history(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    query: str | None = Query(default=None, max_length=120),
    event_type: str | None = Query(default=None, max_length=64),
) -> HistoryListResponse:
    """Return newest-first safe activity history with optional search filters."""

    service = _service(request)
    account_id = await resolve_v1_account_id(request)
    page = await _run(
        service.list_history(
            account_id=account_id,
            limit=limit,
            offset=offset,
            query=query,
            event_type=event_type,
        )
    )
    return _history_response(page)


@router.post("/history/export", response_model=ExportFileResponse)
async def export_history(
    payload: HistoryExportRequest,
    request: Request,
) -> ExportFileResponse:
    """Build a safe history CSV after explicit confirmation."""

    service = _service(request)
    account_id = await resolve_v1_account_id(request)
    export = await _run(
        service.export_history_csv(
            account_id=account_id,
            confirmed=payload.confirmed,
            query=payload.query,
            event_type=payload.event_type,
        )
    )
    return _export_response(export)


@router.post("/queue/export", response_model=ExportFileResponse)
async def export_queue(
    payload: QueueExportRequest,
    request: Request,
) -> ExportFileResponse:
    """Build a queue results CSV (including invitation links) after confirmation."""

    service = _service(request)
    account_id = await resolve_v1_account_id(request)
    export = await _run(
        service.export_queue_csv(
            account_id=account_id,
            confirmed=payload.confirmed,
        )
    )
    return _export_response(export)


# --------------------------------------------- account-scoped V2 endpoints


@router.get("/accounts/{account_id}/queue", response_model=QueueStateResponse)
async def get_account_queue(account_id: int, request: Request) -> QueueStateResponse:
    """Return one account's persistent queue state."""

    service = _service(request)
    return _state_response(await _run(service.get_state(account_id=account_id)))


@router.post(
    "/accounts/{account_id}/queue/batch/preview",
    response_model=QueueBatchPreviewResponse,
)
async def preview_queue_batch(
    account_id: int,
    payload: QueueBatchSelectionRequest,
    request: Request,
) -> QueueBatchPreviewResponse:
    """Classify selected collected links before adding them to the queue."""

    service = _service(request)
    result = await _run(service.preview_collected_links(account_id, payload.link_ids))
    return _batch_preview_response(result)


@router.post(
    "/accounts/{account_id}/queue/batch",
    response_model=QueueBatchAddResponse,
)
async def add_queue_batch(
    account_id: int,
    payload: QueueBatchSelectionRequest,
    request: Request,
) -> QueueBatchAddResponse:
    """Add eligible collected links to one account's queue."""

    service = _service(request)
    result = await _run(service.add_collected_links(account_id, payload.link_ids))
    _notify_worker(request)
    return _batch_add_response(result)


@router.post(
    "/accounts/{account_id}/queue/start",
    response_model=QueueStateResponse,
)
async def start_account_queue(
    account_id: int,
    request: Request,
    payload: QueueStartRequest | None = None,
) -> QueueStateResponse:
    """Start one account's queue after confirmation and its own auth check."""

    service = _service(request)
    confirmed = payload.confirmed if payload is not None else False

    async def operation() -> QueueState:
        connected = (
            await _telegram_connected(request, account_id) if confirmed else False
        )
        return await service.start(
            telegram_connected=connected,
            confirmed=confirmed,
            account_id=account_id,
        )

    state = await _run(operation())
    _notify_worker(request)
    return _state_response(state)


@router.post(
    "/accounts/{account_id}/queue/pause",
    response_model=QueueStateResponse,
)
async def pause_account_queue(account_id: int, request: Request) -> QueueStateResponse:
    """Pause one account's running queue."""

    service = _service(request)
    state = await _run(service.pause(account_id=account_id))
    _notify_worker(request)
    return _state_response(state)


@router.post(
    "/accounts/{account_id}/queue/resume",
    response_model=QueueStateResponse,
)
async def resume_account_queue(account_id: int, request: Request) -> QueueStateResponse:
    """Resume one account's paused queue."""

    service = _service(request)

    async def operation() -> QueueState:
        connected = await _telegram_connected(request, account_id)
        return await service.resume(
            telegram_connected=connected,
            account_id=account_id,
        )

    state = await _run(operation())
    _notify_worker(request)
    return _state_response(state)


@router.post(
    "/accounts/{account_id}/queue/stop",
    response_model=QueueStateResponse,
)
async def stop_account_queue(account_id: int, request: Request) -> QueueStateResponse:
    """Stop one account's active queue."""

    service = _service(request)
    state = await _run(service.stop(account_id=account_id))
    _notify_worker(request)
    return _state_response(state)


@router.post(
    "/accounts/{account_id}/queue/items/{item_id}/retry",
    response_model=QueueStateResponse,
)
async def retry_account_item(
    account_id: int,
    item_id: int,
    request: Request,
) -> QueueStateResponse:
    """Return one item of the account's queue to pending."""

    service = _service(request)
    state = await _run(service.retry_item(item_id, account_id=account_id))
    _notify_worker(request)
    return _state_response(state)


@router.delete(
    "/accounts/{account_id}/queue/items/{item_id}",
    response_model=QueueStateResponse,
)
async def remove_account_item(
    account_id: int,
    item_id: int,
    request: Request,
) -> QueueStateResponse:
    """Remove one item from the account's queue."""

    service = _service(request)
    state = await _run(service.remove_item(item_id, account_id=account_id))
    _notify_worker(request)
    return _state_response(state)


@router.post(
    "/accounts/{account_id}/queue/clear-completed",
    response_model=ClearCompletedResponse,
)
async def clear_account_completed(
    account_id: int,
    request: Request,
) -> ClearCompletedResponse:
    """Remove finished items from one account's queue."""

    service = _service(request)
    result = await _run(service.clear_completed(account_id=account_id))
    _notify_worker(request)
    return ClearCompletedResponse(
        removed=result.removed,
        state=_state_response(result.state),
    )


@router.get(
    "/accounts/{account_id}/history",
    response_model=HistoryListResponse,
)
async def list_account_history(
    account_id: int,
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    query: str | None = Query(default=None, max_length=120),
    event_type: str | None = Query(default=None, max_length=64),
) -> HistoryListResponse:
    """Return one account's newest-first safe activity history."""

    service = _service(request)
    page = await _run(
        service.list_history(
            account_id=account_id,
            limit=limit,
            offset=offset,
            query=query,
            event_type=event_type,
        )
    )
    return _history_response(page)


@router.post(
    "/accounts/{account_id}/history/export",
    response_model=ExportFileResponse,
)
async def export_account_history(
    account_id: int,
    payload: HistoryExportRequest,
    request: Request,
) -> ExportFileResponse:
    """Build one account's safe history CSV after confirmation."""

    service = _service(request)
    export = await _run(
        service.export_history_csv(
            account_id=account_id,
            confirmed=payload.confirmed,
            query=payload.query,
            event_type=payload.event_type,
        )
    )
    return _export_response(export)


@router.post(
    "/accounts/{account_id}/queue/export",
    response_model=ExportFileResponse,
)
async def export_account_queue(
    account_id: int,
    payload: QueueExportRequest,
    request: Request,
) -> ExportFileResponse:
    """Build one account's queue results CSV after confirmation."""

    service = _service(request)
    export = await _run(
        service.export_queue_csv(
            account_id=account_id,
            confirmed=payload.confirmed,
        )
    )
    return _export_response(export)
