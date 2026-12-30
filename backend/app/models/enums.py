"""Persistent enum values.

Values are stored as plain strings in SQLite with CHECK constraints so the
schema stays readable in migration files and stable across upgrades.
"""

from __future__ import annotations

from enum import Enum


class QueueStatus(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"
    COMPLETED = "completed"


class ItemStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    JOINED = "joined"
    ALREADY_JOINED = "already_joined"
    APPROVAL_REQUIRED = "approval_required"
    INVALID = "invalid"
    EXPIRED = "expired"
    FAILED = "failed"
    RATE_LIMITED = "rate_limited"


class LinkType(str, Enum):
    PUBLIC_USERNAME = "public_username"
    PRIVATE_INVITE = "private_invite"


class AccountKind(str, Enum):
    TELEGRAM = "telegram"
    LEGACY_V1 = "legacy_v1"


class ConnectionStatus(str, Enum):
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    ATTENTION = "attention"
    REMOVED = "removed"


class AccessRequirement(str, Enum):
    DIRECT = "direct"
    APPROVAL_REQUIRED = "approval_required"
    UNKNOWN = "unknown"


class CollectedLinkStatus(str, Enum):
    PENDING_VALIDATION = "pending_validation"
    ACTIVE = "active"
    EXPIRED = "expired"
    INVALID = "invalid"
    JOINED = "joined"
    ALREADY_MEMBER = "already_member"
    APPROVAL_PENDING = "approval_pending"
    FAILED = "failed"
    RATE_LIMITED = "rate_limited"


def sql_in(column: str, enum_type: type[Enum]) -> str:
    """Render a SQL ``IN`` list for the values of a string enum."""

    values = ", ".join(f"'{member.value}'" for member in enum_type)
    return f"{column} IN ({values})"
