"""Schemas for health and lifecycle endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class DatabaseHealth(BaseModel):
    status: Literal["ok", "unavailable"]
    schema_revision: str | None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: Literal["telejoin-backend"] = "telejoin-backend"
    version: str
    uptime_seconds: float
    database: DatabaseHealth


class ShutdownResponse(BaseModel):
    status: Literal["shutting_down"] = "shutting_down"
