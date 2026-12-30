"""Schemas for the persistent link queue and activity history."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool


class LinkBatchRequest(BaseModel):
    """Raw pasted text containing up to 50 Telegram links."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=120_000)


class QueueStartRequest(BaseModel):
    """Explicit confirmation before the account joins queued communities."""

    model_config = ConfigDict(extra="forbid")

    confirmed: StrictBool = False


class LinkReviewEntry(BaseModel):
    index: int
    raw_display: str
    status: str
    kind: Literal["public_username", "private_invite"] | None = None
    display: str
    public_username: str | None = None
    normalized_url: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class LinkPreviewSummary(BaseModel):
    total: int
    ready: int
    duplicate_batch: int
    duplicate_queue: int
    invalid: int


class LinkPreviewResponse(BaseModel):
    entries: list[LinkReviewEntry]
    summary: LinkPreviewSummary


class LinkAddSummary(BaseModel):
    total: int
    added: int
    duplicate_batch: int
    duplicate_queue: int
    invalid: int


class QueueInfoResponse(BaseModel):
    id: int
    name: str
    status: Literal["idle", "running", "paused", "stopped", "completed"]
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    paused_at: datetime | None = None
    stopped_at: datetime | None = None
    completed_at: datetime | None = None
    account_id: int | None = None


ItemStatusLiteral = Literal[
    "pending",
    "processing",
    "joined",
    "already_joined",
    "approval_required",
    "invalid",
    "expired",
    "failed",
    "rate_limited",
]


class QueueItemResponse(BaseModel):
    id: int
    queue_id: int
    position: int
    link_type: Literal["public_username", "private_invite"]
    display: str
    public_username: str | None = None
    normalized_url: str | None = None
    community_id: int | None = None
    community_username: str | None = None
    community_title: str | None = None
    status: ItemStatusLiteral
    error_code: str | None = None
    error_message: str | None = None
    retry_at: datetime | None = None
    attempt_count: int
    created_at: datetime
    updated_at: datetime
    processed_at: datetime | None = None
    collected_link_id: int | None = None
    batch_number: int | None = None
    batch_position: int | None = None


class QueueCountsResponse(BaseModel):
    pending: int = 0
    processing: int = 0
    joined: int = 0
    already_joined: int = 0
    approval_required: int = 0
    invalid: int = 0
    expired: int = 0
    failed: int = 0
    rate_limited: int = 0


class QueueStateResponse(BaseModel):
    queue: QueueInfoResponse | None = None
    items: list[QueueItemResponse] = Field(default_factory=list)
    counts: QueueCountsResponse
    total: int = 0


class LinkAddResponse(BaseModel):
    entries: list[LinkReviewEntry]
    summary: LinkAddSummary
    queue: QueueStateResponse


class ClearCompletedResponse(BaseModel):
    removed: int
    state: QueueStateResponse


class HistoryEventResponse(BaseModel):
    id: int
    event_type: str
    queue_id: int | None = None
    queue_item_id: int | None = None
    account_id: int | None = None
    message: str
    details: dict[str, Any] | None = None
    created_at: datetime


class HistoryListResponse(BaseModel):
    events: list[HistoryEventResponse]
    total: int
    limit: int
    offset: int


class QueueBatchSelectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    link_ids: list[int] = Field(min_length=1, max_length=5000)


class QueueBatchEntryResponse(BaseModel):
    link_id: int
    display: str | None = None
    link_type: str | None = None
    status: str | None = None
    effective_status: str | None = None
    access_requirement: str | None = None
    outcome: str
    eligible: bool
    requires_approval: bool
    needs_validation: bool
    added: bool = False


class QueueBatchSummary(BaseModel):
    total: int
    eligible: int
    added: int
    approval_required: int
    already_member: int
    invalid: int
    expired: int
    unavailable: int
    needs_validation: int
    duplicate_batch: int
    duplicate_queue: int
    missing: int
    already_queued: int


class QueueBatchPreviewResponse(BaseModel):
    entries: list[QueueBatchEntryResponse]
    summary: QueueBatchSummary


class QueueBatchAddResponse(BaseModel):
    entries: list[QueueBatchEntryResponse]
    summary: QueueBatchSummary
    queue: QueueStateResponse
