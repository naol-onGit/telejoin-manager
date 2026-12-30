"""Schemas for account-scoped collected links and clipboard-safe copy."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CollectedLinkExtractRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=120_000)


class CollectedLinkReviewResponse(BaseModel):
    index: int
    status: str
    link_id: int | None = None
    link_type: Literal["public_username", "private_invite"] | None = None
    display: str
    raw_display: str
    public_username: str | None = None
    normalized_url: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class CollectedLinkExtractSummary(BaseModel):
    total: int
    ready: int
    duplicate_library: int
    duplicate_batch: int
    invalid: int


class CollectedLinkAddSummary(BaseModel):
    total: int
    added: int
    duplicate_library: int
    duplicate_batch: int
    invalid: int


class CollectedLinkExtractResponse(BaseModel):
    entries: list[CollectedLinkReviewResponse]
    summary: CollectedLinkExtractSummary


class CollectedLinkAddResponse(BaseModel):
    entries: list[CollectedLinkReviewResponse]
    summary: CollectedLinkAddSummary


class CollectedLinkRecord(BaseModel):
    id: int
    account_id: int
    link_type: Literal["public_username", "private_invite"]
    display: str
    public_username: str | None = None
    normalized_url: str | None = None
    original_url: str | None = None
    community_id: int | None = None
    community_name: str | None = None
    community_username: str | None = None
    access_requirement: Literal["direct", "approval_required", "unknown"]
    status: str
    effective_status: str
    manual_override_status: str | None = None
    manual_override_note: str | None = None
    manual_override_at: datetime | None = None
    last_validated_at: datetime | None = None
    validation_evidence_code: str | None = None
    validation_evidence_message: str | None = None
    added_at: datetime
    updated_at: datetime
    removed_at: datetime | None = None


class CollectedLinkListResponse(BaseModel):
    links: list[CollectedLinkRecord]
    total: int
    limit: int
    offset: int
    counts: dict[str, int]


class CollectedLinkEnvelope(BaseModel):
    link: CollectedLinkRecord


class CollectedLinkOverrideRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str | None = None
    note: str | None = Field(default=None, max_length=500)


class LinkCopyResponse(BaseModel):
    link_id: int
    link_type: Literal["public_username", "private_invite"]
    url: str
