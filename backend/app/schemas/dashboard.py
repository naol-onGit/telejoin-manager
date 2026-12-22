"""Schemas for dashboard analytics and local file exports."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, StrictBool, Field

from app.schemas.queue import (
    HistoryEventResponse,
    QueueCountsResponse,
    QueueInfoResponse,
)


class DashboardResponse(BaseModel):
    queue: QueueInfoResponse | None = None
    counts: QueueCountsResponse
    total: int = 0
    finished: int = 0
    successful: int = 0
    success_rate: int | None = None
    needs_attention: int = 0
    pending: int = 0
    processed_last_7_days: int = 0
    joined_last_7_days: int = 0
    history_total: int = 0
    events_last_7_days: int = 0
    last_activity_at: datetime | None = None
    recent_events: list[HistoryEventResponse] = Field(default_factory=list)


class ExportFileResponse(BaseModel):
    filename: str
    content: str
    row_count: int
    truncated: bool = False
    includes_plaintext_invites: bool = False


class QueueExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed: StrictBool = False


class HistoryExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed: StrictBool = False
    query: str | None = Field(default=None, max_length=120)
    event_type: str | None = Field(default=None, max_length=64)
