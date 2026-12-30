"""Authenticated account-scoped endpoints for the collected-link library."""

from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, status

from app.schemas.links import (
    CollectedLinkAddResponse,
    CollectedLinkAddSummary,
    CollectedLinkEnvelope,
    CollectedLinkExtractRequest,
    CollectedLinkExtractResponse,
    CollectedLinkExtractSummary,
    CollectedLinkListResponse,
    CollectedLinkOverrideRequest,
    CollectedLinkRecord,
    CollectedLinkReviewResponse,
    LinkCopyResponse,
)
from app.services.account_scope import AccountScopeError
from app.services.collected_link_service import (
    CollectedLinkAddResult,
    CollectedLinkPage,
    CollectedLinkPreview,
    CollectedLinkService,
    CollectedLinkSnapshot,
    LinkCopyResult,
    LinkServiceError,
)
from app.services.session_crypto import SecretStorageError

logger = logging.getLogger("telejoin.links")
router = APIRouter(tags=["links"])


def _service(request: Request) -> CollectedLinkService:
    service = getattr(request.app.state, "collected_link_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "backend_unavailable",
                "message": "The local link service is not ready.",
                "hint": "Wait for the local service to finish starting, then retry.",
                "retry_after": None,
            },
        )
    return service


def _http_error(error: LinkServiceError | AccountScopeError) -> HTTPException:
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
    except (LinkServiceError, AccountScopeError) as error:
        raise _http_error(error) from error
    except SecretStorageError as error:
        logger.error("Protected link storage failed (%s)", type(error).__name__)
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
        logger.error("Link operation failed (%s)", type(error).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "internal_error",
                "message": "The local service could not complete the link request.",
                "hint": "Open the logs folder for details, then retry.",
                "retry_after": None,
            },
        ) from error


def _record(snapshot: CollectedLinkSnapshot) -> CollectedLinkRecord:
    return CollectedLinkRecord(**asdict(snapshot))


def _review(entry: Any) -> CollectedLinkReviewResponse:
    return CollectedLinkReviewResponse(**asdict(entry))


def _extract_response(result: CollectedLinkPreview) -> CollectedLinkExtractResponse:
    return CollectedLinkExtractResponse(
        entries=[_review(entry) for entry in result.entries],
        summary=CollectedLinkExtractSummary(**result.summary),
    )


def _add_response(result: CollectedLinkAddResult) -> CollectedLinkAddResponse:
    return CollectedLinkAddResponse(
        entries=[_review(entry) for entry in result.entries],
        summary=CollectedLinkAddSummary(**result.summary),
    )


def _list_response(page: CollectedLinkPage) -> CollectedLinkListResponse:
    return CollectedLinkListResponse(
        links=[_record(link) for link in page.links],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        counts=page.counts,
    )


@router.get("/accounts/{account_id}/links", response_model=CollectedLinkListResponse)
async def list_links(
    account_id: int,
    request: Request,
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    access_requirement: str | None = Query(default=None, max_length=32),
    search: str | None = Query(default=None, max_length=120),
    include_removed: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> CollectedLinkListResponse:
    """List collected links owned by one account."""

    service = _service(request)
    page = await _run(
        service.list_links(
            account_id,
            status=status_filter,
            access_requirement=access_requirement,
            search=search,
            include_removed=include_removed,
            limit=limit,
            offset=offset,
        )
    )
    return _list_response(page)


@router.post(
    "/accounts/{account_id}/links/extract",
    response_model=CollectedLinkExtractResponse,
)
async def extract_links(
    account_id: int,
    payload: CollectedLinkExtractRequest,
    request: Request,
) -> CollectedLinkExtractResponse:
    """Preview Telegram links extracted from pasted message text."""

    service = _service(request)
    result = await _run(service.extract_preview(account_id, payload.text))
    return _extract_response(result)


@router.post("/accounts/{account_id}/links", response_model=CollectedLinkAddResponse)
async def add_links(
    account_id: int,
    payload: CollectedLinkExtractRequest,
    request: Request,
) -> CollectedLinkAddResponse:
    """Extract and persist Telegram links in one account's library."""

    service = _service(request)
    result = await _run(service.add_links(account_id, payload.text))
    return _add_response(result)


@router.get("/accounts/{account_id}/links/{link_id}", response_model=CollectedLinkEnvelope)
async def get_link(account_id: int, link_id: int, request: Request) -> CollectedLinkEnvelope:
    """Return one collected link owned by the account."""

    service = _service(request)
    snapshot = await _run(service.get_link(account_id, link_id))
    return CollectedLinkEnvelope(link=_record(snapshot))


@router.post(
    "/accounts/{account_id}/links/{link_id}/validate",
    response_model=CollectedLinkEnvelope,
)
async def validate_link(
    account_id: int,
    link_id: int,
    request: Request,
) -> CollectedLinkEnvelope:
    """Inspect a collected link against Telegram without joining it."""

    service = _service(request)
    snapshot = await _run(service.validate_link(account_id, link_id))
    return CollectedLinkEnvelope(link=_record(snapshot))


@router.put(
    "/accounts/{account_id}/links/{link_id}/override",
    response_model=CollectedLinkEnvelope,
)
async def override_link(
    account_id: int,
    link_id: int,
    payload: CollectedLinkOverrideRequest,
    request: Request,
) -> CollectedLinkEnvelope:
    """Set or clear a manual link status override."""

    service = _service(request)
    snapshot = await _run(
        service.update_override(
            account_id,
            link_id,
            status=payload.status,
            note=payload.note,
        )
    )
    return CollectedLinkEnvelope(link=_record(snapshot))


@router.delete(
    "/accounts/{account_id}/links/{link_id}",
    response_model=CollectedLinkEnvelope,
)
async def remove_link(account_id: int, link_id: int, request: Request) -> CollectedLinkEnvelope:
    """Remove a link from the library while preserving queue history."""

    service = _service(request)
    snapshot = await _run(service.remove_link(account_id, link_id))
    return CollectedLinkEnvelope(link=_record(snapshot))


@router.post(
    "/accounts/{account_id}/links/{link_id}/copy",
    response_model=LinkCopyResponse,
)
async def copy_link(account_id: int, link_id: int, request: Request) -> LinkCopyResponse:
    """Resolve a link's plaintext URL for main-process clipboard copy."""

    service = _service(request)
    result: LinkCopyResult = await _run(service.resolve_copy(account_id, link_id))
    return LinkCopyResponse(
        link_id=result.link_id,
        link_type=result.link_type,  # type: ignore[arg-type]
        url=result.url,
    )
