"""Persistent invitation queue service.

Parses and classifies pasted Telegram links, stores the queue in SQLite, and
owns every queue state transition. Public usernames are stored in plain text;
private invitation URLs are encrypted with the DPAPI-wrapped AES-256-GCM key
and deduplicated with a keyed HMAC fingerprint, so plaintext invite codes never
reach disk, logs, or API responses.

Milestone 6 adds the queue-side worker coordination: atomic sequential
claiming, rate-limit scheduling, outcome persistence, completion, and clean
shutdown. The Telethon join calls themselves live in ``app.telegram`` and the
in-process runner lives in ``app.workers``.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models.activity_log import ActivityLog
from app.models.collected_link import CollectedLink
from app.models.enums import (
    AccessRequirement,
    CollectedLinkStatus,
    ItemStatus,
    LinkType,
    QueueStatus,
)
from app.models.queue import Queue, QueueItem
from app.services.account_scope import require_account
from app.services.csv_export import CsvExport, build_csv
from app.services.link_keys import (
    FINGERPRINT_DOMAIN,
    INVITE_URL_PURPOSE,
    get_fingerprint_key,
    link_fingerprint,
)
from app.services.link_parser import (
    LinkParseError,
    ParsedLink,
    mask_for_display,
    parse_link,
    split_batch,
)
from app.services.session_crypto import ProtectedKeyStore, SecretCipher, SecretStorageError
from app.telegram.join_engine import JoinOutcome

logger = logging.getLogger("telejoin.queue")
MAX_BATCH_TEXT_LENGTH = 120_000
MAX_EXPORT_ROWS = 10_000
SEVEN_DAYS = timedelta(days=7)

TERMINAL_STATUSES = frozenset(
    {
        ItemStatus.JOINED.value,
        ItemStatus.ALREADY_JOINED.value,
        ItemStatus.APPROVAL_REQUIRED.value,
        ItemStatus.INVALID.value,
        ItemStatus.EXPIRED.value,
        ItemStatus.FAILED.value,
    }
)

RETRYABLE_STATUSES = frozenset(
    {
        ItemStatus.FAILED.value,
        ItemStatus.RATE_LIMITED.value,
        ItemStatus.INVALID.value,
        ItemStatus.EXPIRED.value,
    }
)

ALL_ITEM_STATUSES = tuple(status.value for status in ItemStatus)


class QueueError(Exception):
    """A safe, structured queue error for the API and UI."""

    def __init__(
        self,
        code: str,
        message: str,
        hint: str,
        *,
        http_status: int = 400,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.http_status = http_status
        self.retry_after = retry_after


@dataclass(frozen=True)
class QueueInfo:
    id: int
    name: str
    status: str
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    paused_at: datetime | None
    stopped_at: datetime | None
    completed_at: datetime | None
    account_id: int | None = None


@dataclass(frozen=True)
class QueueItemSnapshot:
    id: int
    queue_id: int
    position: int
    link_type: str
    display: str
    public_username: str | None
    normalized_url: str | None
    community_id: int | None
    community_username: str | None
    community_title: str | None
    status: str
    error_code: str | None
    error_message: str | None
    retry_at: datetime | None
    attempt_count: int
    created_at: datetime
    updated_at: datetime
    processed_at: datetime | None
    collected_link_id: int | None = None
    batch_number: int | None = None
    batch_position: int | None = None


@dataclass(frozen=True)
class QueueState:
    queue: QueueInfo | None
    items: list[QueueItemSnapshot]
    counts: dict[str, int]
    total: int


@dataclass(frozen=True)
class LinkReviewEntry:
    index: int
    raw_display: str
    status: str
    kind: str | None
    display: str
    public_username: str | None
    normalized_url: str | None
    error_code: str | None
    error_message: str | None


@dataclass(frozen=True)
class LinkPreview:
    entries: list[LinkReviewEntry]
    summary: dict[str, int]


@dataclass(frozen=True)
class LinkAddResult:
    entries: list[LinkReviewEntry]
    summary: dict[str, int]
    state: QueueState


@dataclass(frozen=True)
class ClearCompletedResult:
    removed: int
    state: QueueState


@dataclass(frozen=True)
class HistoryEvent:
    id: int
    event_type: str
    queue_id: int | None
    queue_item_id: int | None
    message: str
    details: dict[str, Any] | None
    created_at: datetime
    account_id: int | None = None


@dataclass(frozen=True)
class HistoryPage:
    events: list[HistoryEvent]
    total: int
    limit: int
    offset: int


@dataclass(frozen=True)
class DashboardStats:
    queue: QueueInfo | None
    counts: dict[str, int]
    total: int
    finished: int
    successful: int
    success_rate: int | None
    needs_attention: int
    pending: int
    processed_last_7_days: int
    joined_last_7_days: int
    history_total: int
    events_last_7_days: int
    last_activity_at: datetime | None
    recent_events: list[HistoryEvent]


@dataclass(frozen=True)
class _ReviewedToken:
    entry: LinkReviewEntry
    parsed: ParsedLink | None
    fingerprint: str | None


@dataclass(frozen=True)
class QueueBatchEntry:
    """One collected link classified for an intelligent batch queue run."""

    link_id: int
    display: str | None
    link_type: str | None
    status: str | None
    effective_status: str | None
    access_requirement: str | None
    outcome: str
    eligible: bool
    requires_approval: bool
    needs_validation: bool
    added: bool = False


@dataclass(frozen=True)
class QueueBatchPreview:
    entries: list[QueueBatchEntry]
    summary: dict[str, int]


@dataclass(frozen=True)
class QueueBatchAddResult:
    entries: list[QueueBatchEntry]
    summary: dict[str, int]
    state: QueueState


@dataclass(frozen=True)
class WorkerClaim:
    """One item atomically claimed for the sequential Telegram worker."""

    queue_id: int
    item_id: int
    position: int
    link_type: str
    public_username: str | None = None
    invite_url: str | None = field(default=None, repr=False)
    account_id: int | None = None


@dataclass(frozen=True)
class WorkerStep:
    """Directive returned to the worker loop after inspecting the queue."""

    kind: str  # "idle" | "complete" | "wait" | "process" | "continue"
    wait_seconds: float | None = None
    claim: WorkerClaim | None = None


@dataclass(frozen=True)
class WorkerOutcomeResult:
    recorded: bool
    fatal_auth: bool = False
    queue_completed: bool = False


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _empty_counts() -> dict[str, int]:
    return {status: 0 for status in ALL_ITEM_STATUSES}


def _batch_error(error: LinkParseError) -> QueueError:
    hints = {
        "empty_input": "Paste one Telegram link per line or separate them with spaces.",
        "too_many_links": "Split the list into batches of 50 or fewer links.",
    }
    return QueueError(
        error.code,
        error.message,
        hints.get(
            error.code,
            "Use public links like t.me/username or private invites like t.me/+invite.",
        ),
    )


class QueueService:
    """Single persistent queue with validated, encrypted link storage."""

    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        key_store: ProtectedKeyStore | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._key_store = key_store or ProtectedKeyStore(settings.session_key_path)
        self._cipher = SecretCipher(self._key_store)
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ reads

    async def get_state(self, *, account_id: int | None = None) -> QueueState:
        async with self._lock:
            async with self._session_factory() as session:
                if account_id is not None:
                    await require_account(session, account_id)
                return await self._state(session, account_id)

    async def list_history(
        self,
        *,
        account_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
        query: str | None = None,
        event_type: str | None = None,
    ) -> HistoryPage:
        conditions = self._history_conditions(query, event_type, account_id=account_id)
        async with self._lock:
            async with self._session_factory() as session:
                if account_id is not None:
                    await require_account(session, account_id)
                total_statement = select(func.count()).select_from(ActivityLog)
                if conditions:
                    total_statement = total_statement.where(*conditions)
                total = int((await session.execute(total_statement)).scalar_one())
                rows_statement = select(ActivityLog)
                if conditions:
                    rows_statement = rows_statement.where(*conditions)
                rows = (
                    await session.execute(
                        rows_statement.order_by(
                            ActivityLog.created_at.desc(), ActivityLog.id.desc()
                        )
                        .limit(limit)
                        .offset(offset)
                    )
                ).scalars()
                events = [self._history_event(row) for row in rows]
                return HistoryPage(events=events, total=total, limit=limit, offset=offset)

    async def dashboard_stats(
        self,
        *,
        account_id: int | None = None,
    ) -> DashboardStats:
        """Return account-scoped aggregate queue and activity analytics."""

        now = _utcnow()
        cutoff = now - SEVEN_DAYS
        async with self._lock:
            async with self._session_factory() as session:
                if account_id is not None:
                    await require_account(session, account_id)
                state = await self._state(session, account_id)
                counts = dict(state.counts)
                successful = counts.get(ItemStatus.JOINED.value, 0) + counts.get(
                    ItemStatus.ALREADY_JOINED.value, 0
                )
                outcomes = successful + sum(
                    counts.get(status, 0)
                    for status in (
                        ItemStatus.APPROVAL_REQUIRED.value,
                        ItemStatus.INVALID.value,
                        ItemStatus.EXPIRED.value,
                        ItemStatus.FAILED.value,
                    )
                )
                success_rate = round(successful * 100 / outcomes) if outcomes else None
                finished = sum(counts.get(status, 0) for status in TERMINAL_STATUSES)
                needs_attention = sum(
                    counts.get(status, 0)
                    for status in (
                        ItemStatus.FAILED.value,
                        ItemStatus.RATE_LIMITED.value,
                        ItemStatus.INVALID.value,
                        ItemStatus.EXPIRED.value,
                    )
                )
                processed_recent = 0
                joined_recent = 0
                for item in state.items:
                    processed_at = _aware(item.processed_at)
                    if processed_at is not None and processed_at >= cutoff:
                        processed_recent += 1
                        if item.status in {
                            ItemStatus.JOINED.value,
                            ItemStatus.ALREADY_JOINED.value,
                        }:
                            joined_recent += 1

                scope_conditions = [self._account_condition(account_id)]
                history_total = int(
                    (
                        await session.execute(
                            select(func.count())
                            .select_from(ActivityLog)
                            .where(*scope_conditions)
                        )
                    ).scalar_one()
                )
                events_recent = int(
                    (
                        await session.execute(
                            select(func.count())
                            .select_from(ActivityLog)
                            .where(
                                *scope_conditions,
                                ActivityLog.created_at >= cutoff,
                            )
                        )
                    ).scalar_one()
                )
                recent_rows = list(
                    (
                        await session.execute(
                            select(ActivityLog)
                            .where(*scope_conditions)
                            .order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
                            .limit(5)
                        )
                    )
                    .scalars()
                    .all()
                )
                recent_events = [self._history_event(row) for row in recent_rows]
                last_activity_at = (
                    _aware(recent_events[0].created_at) if recent_events else None
                )
                return DashboardStats(
                    queue=state.queue,
                    counts=counts,
                    total=state.total,
                    finished=finished,
                    successful=successful,
                    success_rate=success_rate,
                    needs_attention=needs_attention,
                    pending=counts.get(ItemStatus.PENDING.value, 0),
                    processed_last_7_days=processed_recent,
                    joined_last_7_days=joined_recent,
                    history_total=history_total,
                    events_last_7_days=events_recent,
                    last_activity_at=last_activity_at,
                    recent_events=recent_events,
                )

    async def export_history_csv(
        self,
        *,
        account_id: int | None = None,
        confirmed: bool,
        query: str | None = None,
        event_type: str | None = None,
    ) -> CsvExport:
        """Export filtered safe activity history as CSV (no invite secrets).

        The caller must pass explicit confirmation before a plaintext CSV file
        is created on disk.
        """

        if not confirmed:
            raise QueueError(
                "confirmation_required",
                "Exporting history requires explicit confirmation.",
                (
                    "CSV files are plaintext files saved outside the application "
                    "data folder. Confirm that you want to export history."
                ),
                http_status=400,
            )
        conditions = self._history_conditions(query, event_type, account_id=account_id)
        async with self._lock:
            async with self._session_factory() as session:
                if account_id is not None:
                    await require_account(session, account_id)
                statement = select(ActivityLog)
                if conditions:
                    statement = statement.where(*conditions)
                rows = list(
                    (
                        await session.execute(
                            statement.order_by(
                                ActivityLog.created_at.desc(), ActivityLog.id.desc()
                            ).limit(MAX_EXPORT_ROWS + 1)
                        )
                    )
                    .scalars()
                    .all()
                )
                truncated = len(rows) > MAX_EXPORT_ROWS
                rows = rows[:MAX_EXPORT_ROWS]
                rows_data = [
                    (
                        row.id,
                        _aware(row.created_at) or row.created_at,
                        row.event_type,
                        row.queue_id,
                        row.queue_item_id,
                        row.message,
                        row.details_json,
                    )
                    for row in rows
                ]
        return build_csv(
            "telejoin-history",
            ("id", "created_at", "event_type", "queue_id", "queue_item_id", "message", "details"),
            rows_data,
            truncated=truncated,
        )

    async def export_queue_csv(
        self,
        *,
        account_id: int | None = None,
        confirmed: bool,
    ) -> CsvExport:
        """Export queue results with links, including decrypted private invites.

        The caller must pass explicit confirmation because the CSV contains
        plaintext invitation links by design.
        """

        if not confirmed:
            raise QueueError(
                "confirmation_required",
                "Exporting queue results requires explicit confirmation.",
                (
                    "The CSV file contains plaintext invitation links, including private "
                    "invite links. Confirm that you want to export it."
                ),
                http_status=400,
            )
        async with self._lock:
            async with self._session_factory() as session:
                if account_id is not None:
                    await require_account(session, account_id)
                queue = await self._load_queue(session, account_id)
                items: list[QueueItem] = []
                if queue is not None:
                    items = list(
                        (
                            await session.execute(
                                select(QueueItem)
                                .where(QueueItem.queue_id == queue.id)
                                .order_by(QueueItem.position.asc(), QueueItem.id.asc())
                                .limit(MAX_EXPORT_ROWS + 1)
                            )
                        )
                        .scalars()
                        .all()
                    )
                truncated = len(items) > MAX_EXPORT_ROWS
                items = items[:MAX_EXPORT_ROWS]
                rows: list[tuple[Any, ...]] = []
                has_private = False
                for item in items:
                    if item.link_type == LinkType.PRIVATE_INVITE.value:
                        has_private = True
                        encrypted = item.invite_url_encrypted
                        if not encrypted:
                            raise SecretStorageError("Private invitation is missing")
                        link = self._cipher.decrypt(encrypted, purpose=INVITE_URL_PURPOSE)
                    else:
                        link = item.normalized_url or (
                            f"https://t.me/{item.public_username}" if item.public_username else ""
                        )
                    rows.append(
                        (
                            item.position,
                            item.link_type,
                            link,
                            item.public_username,
                            item.community_id,
                            item.community_username,
                            item.community_title,
                            item.status,
                            item.error_code,
                            item.error_message,
                            _aware(item.retry_at),
                            item.attempt_count,
                            _aware(item.created_at) or item.created_at,
                            _aware(item.updated_at) or item.updated_at,
                            _aware(item.processed_at),
                        )
                    )
        return build_csv(
            "telejoin-queue",
            (
                "position",
                "link_type",
                "link",
                "public_username",
                "community_id",
                "community_username",
                "community_title",
                "status",
                "error_code",
                "error_message",
                "retry_at",
                "attempt_count",
                "created_at",
                "updated_at",
                "processed_at",
            ),
            rows,
            truncated=truncated,
            includes_plaintext_invites=has_private,
        )

    # ------------------------------------------------------------ link review

    async def preview_links(
        self,
        text: str,
        *,
        account_id: int | None = None,
    ) -> LinkPreview:
        tokens = self._split(text)
        async with self._lock:
            async with self._session_factory() as session:
                if account_id is not None:
                    await require_account(session, account_id)
                reviewed = await self._review_tokens(session, tokens, account_id=account_id)
                entries = [item.entry for item in reviewed]
                return LinkPreview(entries=entries, summary=self._preview_summary(entries))

    async def add_links(
        self,
        text: str,
        *,
        account_id: int | None = None,
    ) -> LinkAddResult:
        tokens = self._split(text)
        async with self._lock:
            async with self._session_factory() as session:
                if account_id is not None:
                    await require_account(session, account_id, writable=True)
                reviewed = await self._review_tokens(session, tokens, account_id=account_id)
                addable = [item for item in reviewed if item.entry.status == "ready"]
                entries: list[LinkReviewEntry] = []

                if not addable:
                    entries = [item.entry for item in reviewed]
                    state = await self._state(session, account_id)
                    return LinkAddResult(
                        entries=entries,
                        summary=self._add_summary(entries),
                        state=state,
                    )

                queue = await self._load_queue(session, account_id)
                now = _utcnow()
                if queue is None:
                    queue = Queue(
                        name="Join queue",
                        status=QueueStatus.IDLE.value,
                        created_at=now,
                        updated_at=now,
                        account_id=account_id,
                    )
                    session.add(queue)
                    await session.flush()
                elif queue.status == QueueStatus.COMPLETED.value:
                    queue.status = QueueStatus.IDLE.value
                    queue.completed_at = None
                    queue.updated_at = now

                max_position = int(
                    (
                        await session.execute(
                            select(func.coalesce(func.max(QueueItem.position), 0)).where(
                                QueueItem.queue_id == queue.id
                            )
                        )
                    ).scalar_one()
                )
                next_position = max_position + 1
                added_ids: list[int] = []

                for item in addable:
                    assert item.parsed is not None and item.fingerprint is not None
                    parsed = item.parsed
                    encrypted: str | None = None
                    if parsed.kind == LinkType.PRIVATE_INVITE.value:
                        secret_url = parsed.secret_invite_url
                        if secret_url is None:
                            raise QueueError(
                                "invalid_link",
                                "This private invite link could not be prepared.",
                                "Paste the complete invite link and try again.",
                            )
                        encrypted = self._cipher.encrypt(secret_url, purpose=INVITE_URL_PURPOSE)
                    queue_item = QueueItem(
                        queue_id=queue.id,
                        position=next_position,
                        link_type=parsed.kind,
                        normalized_url=parsed.normalized_url,
                        public_username=parsed.public_username,
                        invite_url_encrypted=encrypted,
                        fingerprint=item.fingerprint,
                        status=ItemStatus.PENDING.value,
                        attempt_count=0,
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(queue_item)
                    await session.flush()
                    added_ids.append(queue_item.id)
                    next_position += 1
                    entries.append(replace(item.entry, status="added"))

                entries_by_index = {entry.index: entry for entry in entries}
                final_entries = [
                    entries_by_index.get(item.entry.index, item.entry) for item in reviewed
                ]
                summary = self._add_summary(final_entries)
                self._log(
                    session,
                    "links_added",
                    (
                        f"Added {summary['added']} link(s) to the queue "
                        f"({summary['duplicate_batch'] + summary['duplicate_queue']} duplicate(s), "
                        f"{summary['invalid']} invalid skipped)."
                    ),
                    account_id=account_id,
                    queue_id=queue.id,
                    details={
                        "added": summary["added"],
                        "duplicate_batch": summary["duplicate_batch"],
                        "duplicate_queue": summary["duplicate_queue"],
                        "invalid": summary["invalid"],
                        "item_ids": added_ids,
                    },
                )
                await session.commit()
                state = await self._state(session, account_id)
                logger.info(
                    "Queue links added (added=%s, duplicates=%s, invalid=%s)",
                    summary["added"],
                    summary["duplicate_batch"] + summary["duplicate_queue"],
                    summary["invalid"],
                )
                return LinkAddResult(entries=final_entries, summary=summary, state=state)

    # -------------------------------------------------- collected-link batches

    async def preview_collected_links(
        self,
        account_id: int,
        link_ids: list[int],
    ) -> QueueBatchPreview:
        """Classify selected collected links for an intelligent batch preview."""

        async with self._lock:
            async with self._session_factory() as session:
                await require_account(session, account_id)
                entries, _links = await self._classify_queue_batch(
                    session,
                    account_id,
                    link_ids,
                )
                return QueueBatchPreview(
                    entries=entries,
                    summary=self._batch_summary(entries),
                )

    async def add_collected_links(
        self,
        account_id: int,
        link_ids: list[int],
    ) -> QueueBatchAddResult:
        """Add eligible collected links to the account's queue in one batch."""

        async with self._lock:
            async with self._session_factory() as session:
                await require_account(session, account_id, writable=True)
                entries, links = await self._classify_queue_batch(
                    session,
                    account_id,
                    link_ids,
                )
                eligible = [entry for entry in entries if entry.eligible]
                if not eligible:
                    state = await self._state(session, account_id)
                    return QueueBatchAddResult(
                        entries=entries,
                        summary=self._batch_summary(entries),
                        state=state,
                    )

                queue = await self._load_queue(session, account_id)
                now = _utcnow()
                if queue is None:
                    queue = Queue(
                        name="Join queue",
                        status=QueueStatus.IDLE.value,
                        created_at=now,
                        updated_at=now,
                        account_id=account_id,
                    )
                    session.add(queue)
                    await session.flush()
                elif queue.status == QueueStatus.COMPLETED.value:
                    queue.status = QueueStatus.IDLE.value
                    queue.completed_at = None
                    queue.updated_at = now

                max_position = int(
                    (
                        await session.execute(
                            select(func.coalesce(func.max(QueueItem.position), 0)).where(
                                QueueItem.queue_id == queue.id
                            )
                        )
                    ).scalar_one()
                )
                max_batch = (
                    await session.execute(
                        select(func.max(QueueItem.batch_number)).where(
                            QueueItem.queue_id == queue.id
                        )
                    )
                ).scalar_one()
                batch_number = int(max_batch or 0) + 1
                next_position = max_position + 1
                added_item_ids: list[int] = []
                added_link_ids: list[int] = []

                for batch_position, entry in enumerate(eligible, start=1):
                    link = links[entry.link_id]
                    is_public = link.link_type == LinkType.PUBLIC_USERNAME.value
                    public_username = link.public_username if is_public else None
                    normalized_url = None
                    if is_public:
                        normalized_url = (
                            link.normalized_url
                            or link.original_url
                            or (
                                f"https://t.me/{public_username}"
                                if public_username
                                else None
                            )
                        )
                    queue_item = QueueItem(
                        queue_id=queue.id,
                        collected_link_id=link.id,
                        batch_number=batch_number,
                        batch_position=batch_position,
                        position=next_position,
                        link_type=link.link_type,
                        normalized_url=normalized_url,
                        public_username=public_username,
                        invite_url_encrypted=(
                            link.invite_url_encrypted if not is_public else None
                        ),
                        fingerprint=link.fingerprint,
                        status=ItemStatus.PENDING.value,
                        attempt_count=0,
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(queue_item)
                    await session.flush()
                    added_item_ids.append(int(queue_item.id))
                    added_link_ids.append(int(link.id))
                    next_position += 1

                added_set = set(added_link_ids)
                final_entries = [
                    replace(entry, added=True)
                    if entry.eligible and entry.link_id in added_set
                    else entry
                    for entry in entries
                ]
                summary = self._batch_summary(final_entries)
                self._log(
                    session,
                    "links_added",
                    (
                        f"Added {summary['added']} link(s) from the link library to the queue "
                        f"(batch {batch_number}, {summary['approval_required']} requiring approval, "
                        f"{summary['already_member'] + summary['invalid'] + summary['expired'] + summary['unavailable']} skipped, "
                        f"{summary['duplicate_batch'] + summary['duplicate_queue']} duplicate(s))."
                    ),
                    account_id=account_id,
                    queue_id=queue.id,
                    details={
                        "added": summary["added"],
                        "batch_number": batch_number,
                        "approval_required": summary["approval_required"],
                        "already_member": summary["already_member"],
                        "invalid": summary["invalid"],
                        "expired": summary["expired"],
                        "unavailable": summary["unavailable"],
                        "needs_validation": summary["needs_validation"],
                        "duplicate_batch": summary["duplicate_batch"],
                        "duplicate_queue": summary["duplicate_queue"],
                        "missing": summary["missing"],
                        "item_ids": added_item_ids,
                        "link_ids": added_link_ids,
                    },
                )
                await session.commit()
                logger.info(
                    "Collected links queued (account_id=%s, added=%s, batch=%s)",
                    account_id,
                    summary["added"],
                    batch_number,
                )
                state = await self._state(session, account_id)
                return QueueBatchAddResult(
                    entries=final_entries,
                    summary=summary,
                    state=state,
                )

    # ------------------------------------------------------ lifecycle control

    async def start(
        self,
        *,
        telegram_connected: bool,
        confirmed: bool = False,
        account_id: int | None = None,
    ) -> QueueState:
        if not confirmed:
            raise QueueError(
                "confirmation_required",
                "Starting the queue requires explicit confirmation.",
                (
                    "Confirm that your Telegram account will join the selected communities "
                    "and that Telegram limits apply."
                ),
                http_status=400,
            )
        async with self._lock:
            async with self._session_factory() as session:
                if account_id is not None:
                    await require_account(session, account_id, writable=True)
                queue = await self._require_queue(session, account_id)
                if queue.status == QueueStatus.RUNNING.value:
                    raise QueueError(
                        "invalid_transition",
                        "The queue is already running.",
                        "Pause or stop the queue before starting it again.",
                        http_status=409,
                    )
                if queue.status == QueueStatus.PAUSED.value:
                    raise QueueError(
                        "invalid_transition",
                        "The queue is paused.",
                        "Use Resume to continue a paused queue.",
                        http_status=409,
                    )
                if queue.status not in {
                    QueueStatus.IDLE.value,
                    QueueStatus.STOPPED.value,
                    QueueStatus.COMPLETED.value,
                }:
                    raise QueueError(
                        "invalid_transition",
                        "The queue cannot be started from its current state.",
                        "Refresh the queue and try again.",
                        http_status=409,
                    )
                ready = int(
                    (
                        await session.execute(
                            select(func.count())
                            .select_from(QueueItem)
                            .where(
                                QueueItem.queue_id == queue.id,
                                QueueItem.status.in_(
                                    (
                                        ItemStatus.PENDING.value,
                                        ItemStatus.RATE_LIMITED.value,
                                    )
                                ),
                            )
                        )
                    ).scalar_one()
                )
                if ready == 0:
                    raise QueueError(
                        "queue_empty",
                        "There are no pending links to process.",
                        "Add links or retry a finished link before starting the queue.",
                        http_status=409,
                    )
                if not telegram_connected:
                    raise QueueError(
                        "telegram_not_connected",
                        "Connect your Telegram account before starting the queue.",
                        "Open Telegram account in the sidebar and sign in, then start the queue.",
                        http_status=409,
                    )
                now = _utcnow()
                queue.status = QueueStatus.RUNNING.value
                queue.started_at = now
                queue.paused_at = None
                queue.stopped_at = None
                queue.completed_at = None
                queue.updated_at = now
                self._log(
                    session,
                    "queue_started",
                    f"Queue started with {ready} pending link(s).",
                    account_id=account_id,
                    queue_id=queue.id,
                    details={"pending": ready},
                )
                await session.commit()
                return await self._state(session, account_id)

    async def pause(self, *, account_id: int | None = None) -> QueueState:
        async with self._lock:
            async with self._session_factory() as session:
                if account_id is not None:
                    await require_account(session, account_id, writable=True)
                queue = await self._require_queue(session, account_id)
                if queue.status != QueueStatus.RUNNING.value:
                    raise QueueError(
                        "invalid_transition",
                        "The queue is not running.",
                        "Only a running queue can be paused.",
                        http_status=409,
                    )
                now = _utcnow()
                queue.status = QueueStatus.PAUSED.value
                queue.paused_at = now
                queue.updated_at = now
                self._log(
                    session,
                    "queue_paused",
                    "Queue paused. The current Telegram action will finish before the queue stops.",
                    account_id=account_id,
                    queue_id=queue.id,
                )
                await session.commit()
                return await self._state(session, account_id)

    async def resume(
        self,
        *,
        telegram_connected: bool,
        account_id: int | None = None,
    ) -> QueueState:
        async with self._lock:
            async with self._session_factory() as session:
                if account_id is not None:
                    await require_account(session, account_id, writable=True)
                queue = await self._require_queue(session, account_id)
                if queue.status != QueueStatus.PAUSED.value:
                    raise QueueError(
                        "invalid_transition",
                        "The queue is not paused.",
                        "Pause a running queue first, then resume it.",
                        http_status=409,
                    )
                if not telegram_connected:
                    raise QueueError(
                        "telegram_not_connected",
                        "Connect your Telegram account before resuming the queue.",
                        "Open Telegram account in the sidebar and sign in, then resume the queue.",
                        http_status=409,
                    )
                now = _utcnow()
                queue.status = QueueStatus.RUNNING.value
                queue.paused_at = None
                queue.updated_at = now
                self._log(
                    session,
                    "queue_resumed",
                    "Queue resumed.",
                    account_id=account_id,
                    queue_id=queue.id,
                )
                await session.commit()
                return await self._state(session, account_id)

    async def stop(self, *, account_id: int | None = None) -> QueueState:
        async with self._lock:
            async with self._session_factory() as session:
                if account_id is not None:
                    await require_account(session, account_id, writable=True)
                queue = await self._require_queue(session, account_id)
                if queue.status not in {QueueStatus.RUNNING.value, QueueStatus.PAUSED.value}:
                    raise QueueError(
                        "invalid_transition",
                        "The queue is not active.",
                        "Only a running or paused queue can be stopped.",
                        http_status=409,
                    )
                now = _utcnow()
                queue.status = QueueStatus.STOPPED.value
                queue.stopped_at = now
                queue.paused_at = None
                queue.updated_at = now
                self._log(
                    session,
                    "queue_stopped",
                    "Queue stopped. Pending links stay in the queue for the next run.",
                    account_id=account_id,
                    queue_id=queue.id,
                )
                await session.commit()
                return await self._state(session, account_id)

    async def retry_item(
        self,
        item_id: int,
        *,
        account_id: int | None = None,
    ) -> QueueState:
        async with self._lock:
            async with self._session_factory() as session:
                if account_id is not None:
                    await require_account(session, account_id, writable=True)
                queue, item = await self._require_item(session, item_id, account_id)
                if item.status == ItemStatus.PROCESSING.value:
                    raise QueueError(
                        "item_processing",
                        "This link is being processed right now.",
                        "Wait for the current Telegram action to finish before retrying it.",
                        http_status=409,
                    )
                if item.status not in RETRYABLE_STATUSES:
                    raise QueueError(
                        "not_retryable",
                        "This link does not need a retry.",
                        "Only link items that are failed, rate limited, invalid, or expired can be retried.",
                        http_status=409,
                    )
                previous = item.status
                now = _utcnow()
                item.status = ItemStatus.PENDING.value
                item.error_code = None
                item.error_message = None
                item.retry_at = None
                item.processed_at = None
                item.updated_at = now
                if queue.status == QueueStatus.COMPLETED.value:
                    queue.status = QueueStatus.IDLE.value
                    queue.completed_at = None
                    queue.updated_at = now
                self._log(
                    session,
                    "item_retried",
                    f"Returned {self._item_label(item)} to pending.",
                    account_id=account_id,
                    queue_id=queue.id,
                    queue_item_id=item.id,
                    details={"item_id": item.id, "previous_status": previous},
                )
                await session.commit()
                return await self._state(session, account_id)

    async def remove_item(
        self,
        item_id: int,
        *,
        account_id: int | None = None,
    ) -> QueueState:
        async with self._lock:
            async with self._session_factory() as session:
                if account_id is not None:
                    await require_account(session, account_id, writable=True)
                queue, item = await self._require_item(session, item_id, account_id)
                if item.status == ItemStatus.PROCESSING.value:
                    raise QueueError(
                        "item_processing",
                        "This link is being processed right now.",
                        "Wait for the current Telegram action to finish before removing it.",
                        http_status=409,
                    )
                label = self._item_label(item)
                previous = item.status
                now = _utcnow()
                await session.delete(item)
                await session.flush()
                remaining = int(
                    (
                        await session.execute(
                            select(func.count())
                            .select_from(QueueItem)
                            .where(QueueItem.queue_id == queue.id)
                        )
                    ).scalar_one()
                )
                if remaining == 0:
                    self._complete_empty_queue(queue, now)
                self._log(
                    session,
                    "item_removed",
                    f"Removed {label} from the queue.",
                    account_id=account_id,
                    queue_id=queue.id,
                    queue_item_id=None,
                    details={"item_id": item_id, "previous_status": previous},
                )
                await session.commit()
                return await self._state(session, account_id)

    async def clear_completed(
        self,
        *,
        account_id: int | None = None,
    ) -> ClearCompletedResult:
        async with self._lock:
            async with self._session_factory() as session:
                if account_id is not None:
                    await require_account(session, account_id, writable=True)
                queue = await self._load_queue(session, account_id)
                if queue is None:
                    return ClearCompletedResult(
                        removed=0,
                        state=await self._state(session, account_id),
                    )
                items = list(
                    (
                        await session.execute(
                            select(QueueItem).where(
                                QueueItem.queue_id == queue.id,
                                QueueItem.status.in_(TERMINAL_STATUSES),
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                if not items:
                    return ClearCompletedResult(
                        removed=0,
                        state=await self._state(session, account_id),
                    )

                removed = len(items)
                for item in items:
                    await session.delete(item)
                await session.flush()
                remaining = int(
                    (
                        await session.execute(
                            select(func.count())
                            .select_from(QueueItem)
                            .where(QueueItem.queue_id == queue.id)
                        )
                    ).scalar_one()
                )
                now = _utcnow()
                if remaining == 0:
                    self._complete_empty_queue(queue, now)
                self._log(
                    session,
                    "completed_cleared",
                    f"Cleared {removed} finished link(s) from the queue.",
                    account_id=queue.account_id,
                    queue_id=queue.id,
                    details={"removed": removed},
                )
                await session.commit()
                logger.info("Queue finished items cleared (removed=%s)", removed)
                return ClearCompletedResult(
                    removed=removed,
                    state=await self._state(session, account_id),
                )

    # ---------------------------------------------------------- app lifecycle

    async def recover_interrupted(self) -> None:
        """Return interrupted work to a safe state after an unclean stop.

        A queue restored at startup is never automatically running. Items that
        were mid-flight go back to ``pending`` so Milestone 6 can re-check
        membership before attempting them again.
        """

        async with self._lock:
            async with self._session_factory() as session:
                now = _utcnow()
                recovered_items = 0
                processing = list(
                    (
                        await session.execute(
                            select(QueueItem).where(
                                QueueItem.status == ItemStatus.PROCESSING.value
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                for item in processing:
                    owner_queue = await session.get(Queue, item.queue_id)
                    item.status = ItemStatus.PENDING.value
                    item.error_code = None
                    item.error_message = None
                    item.retry_at = None
                    item.updated_at = now
                    recovered_items += 1
                    self._log(
                        session,
                        "item_recovered",
                        (
                            f"Returned {self._safe_label(item)} to pending after the app "
                            "stopped while it was processing."
                        ),
                        account_id=owner_queue.account_id if owner_queue else None,
                        queue_id=item.queue_id,
                        queue_item_id=item.id,
                        details={"item_id": item.id, "previous_status": "processing"},
                    )

                recovered_queues = 0
                running = list(
                    (
                        await session.execute(
                            select(Queue).where(Queue.status == QueueStatus.RUNNING.value)
                        )
                    )
                    .scalars()
                    .all()
                )
                for queue in running:
                    queue.status = QueueStatus.PAUSED.value
                    queue.paused_at = now
                    queue.updated_at = now
                    recovered_queues += 1
                    self._log(
                        session,
                        "queue_recovered",
                        "Queue paused after an unexpected restart. Resume when you are ready.",
                        account_id=queue.account_id,
                        queue_id=queue.id,
                        details={"previous_status": "running"},
                    )
                if recovered_items or recovered_queues:
                    await session.commit()
                    logger.info(
                        "Queue recovery complete (items=%s, queues=%s)",
                        recovered_items,
                        recovered_queues,
                    )

    async def shutdown(self) -> None:
        """Pause a running queue cleanly when the backend shuts down."""

        async with self._lock:
            async with self._session_factory() as session:
                running = list(
                    (
                        await session.execute(
                            select(Queue).where(Queue.status == QueueStatus.RUNNING.value)
                        )
                    )
                    .scalars()
                    .all()
                )
                if not running:
                    return
                now = _utcnow()
                for queue in running:
                    queue.status = QueueStatus.PAUSED.value
                    queue.paused_at = now
                    queue.updated_at = now
                    self._log(
                        session,
                        "queue_paused_on_shutdown",
                        "Queue paused because TeleJoin Manager closed.",
                        account_id=queue.account_id,
                        queue_id=queue.id,
                        details={"previous_status": "running"},
                    )
                await session.commit()

    # ------------------------------------------------------- worker support

    async def worker_next(self, *, now: datetime) -> WorkerStep:
        """Claim the next due item, wait for a retry time, or complete.

        Only a running queue yields work. Items are considered strictly in
        position order so an earlier rate-limited invitation holds later
        invitations until its ``retry_at`` is due.
        """

        now_utc = _aware(now) or _utcnow()
        async with self._lock:
            async with self._session_factory() as session:
                running = list(
                    (
                        await session.execute(
                            select(Queue)
                            .where(Queue.status == QueueStatus.RUNNING.value)
                            .order_by(Queue.id.asc())
                        )
                    )
                    .scalars()
                    .all()
                )
                if not running:
                    return WorkerStep(kind="idle")

                wait_candidates: list[float] = []
                completed_any = False
                for queue in running:
                    item = (
                        await session.execute(
                            select(QueueItem)
                            .where(
                                QueueItem.queue_id == queue.id,
                                QueueItem.status.in_(
                                    (
                                        ItemStatus.PENDING.value,
                                        ItemStatus.RATE_LIMITED.value,
                                    )
                                ),
                            )
                            .order_by(QueueItem.position.asc(), QueueItem.id.asc())
                            .limit(1)
                        )
                    ).scalar_one_or_none()

                    if item is None:
                        processing = int(
                            (
                                await session.execute(
                                    select(func.count())
                                    .select_from(QueueItem)
                                    .where(
                                        QueueItem.queue_id == queue.id,
                                        QueueItem.status == ItemStatus.PROCESSING.value,
                                    )
                                )
                            ).scalar_one()
                        )
                        if processing > 0:
                            wait_candidates.append(1.0)
                            continue
                        total = int(
                            (
                                await session.execute(
                                    select(func.count())
                                    .select_from(QueueItem)
                                    .where(QueueItem.queue_id == queue.id)
                                )
                            ).scalar_one()
                        )
                        queue.status = QueueStatus.COMPLETED.value
                        queue.completed_at = now_utc
                        queue.paused_at = None
                        queue.updated_at = now_utc
                        self._log(
                            session,
                            "queue_completed",
                            f"Queue completed. {total} link(s) finished.",
                            account_id=queue.account_id,
                            queue_id=queue.id,
                            details={"total": total},
                        )
                        await session.commit()
                        logger.info(
                            "Queue completed (queue_id=%s, total=%s)",
                            queue.id,
                            total,
                        )
                        completed_any = True
                        continue

                    if item.status == ItemStatus.RATE_LIMITED.value:
                        due = _aware(item.retry_at)
                        if due is not None and due > now_utc:
                            delay = max(0.01, (due - now_utc).total_seconds())
                            wait_candidates.append(delay)
                            continue

                    invite_url: str | None = None
                    if item.link_type == LinkType.PRIVATE_INVITE.value:
                        encrypted = item.invite_url_encrypted
                        try:
                            if not encrypted:
                                raise SecretStorageError("Private invitation is missing")
                            invite_url = self._cipher.decrypt(
                                encrypted,
                                purpose=INVITE_URL_PURPOSE,
                            )
                        except SecretStorageError:
                            item.status = ItemStatus.FAILED.value
                            item.error_code = "storage_error"
                            item.error_message = (
                                "The private invitation could not be read from secure storage."
                            )
                            item.attempt_count = int(item.attempt_count or 0) + 1
                            item.retry_at = None
                            item.processed_at = now_utc
                            item.updated_at = now_utc
                            self._log(
                                session,
                                "item_failed",
                                "Failed to join private invite: Secure storage could not be read.",
                                account_id=queue.account_id,
                                queue_id=queue.id,
                                queue_item_id=item.id,
                                details={
                                    "item_id": item.id,
                                    "status": "failed",
                                    "error_code": "storage_error",
                                },
                            )
                            await session.commit()
                            logger.warning(
                                "Queue item private invitation could not be decrypted "
                                "(item_id=%s)",
                                item.id,
                            )
                            return WorkerStep(kind="continue")

                    claim = WorkerClaim(
                        queue_id=queue.id,
                        item_id=item.id,
                        position=item.position,
                        link_type=item.link_type,
                        public_username=item.public_username,
                        invite_url=invite_url,
                        account_id=queue.account_id,
                    )
                    item.status = ItemStatus.PROCESSING.value
                    item.attempt_count = int(item.attempt_count or 0) + 1
                    item.error_code = None
                    item.error_message = None
                    item.retry_at = None
                    item.processed_at = None
                    item.updated_at = now_utc
                    await session.commit()
                    return WorkerStep(kind="process", claim=claim)

                if wait_candidates:
                    return WorkerStep(kind="wait", wait_seconds=min(wait_candidates))
                if completed_any:
                    return WorkerStep(kind="complete")
                return WorkerStep(kind="idle")

    async def release_claim(self, claim: WorkerClaim, *, now: datetime) -> bool:
        """Return an unstarted claim to ``pending`` after a clean stop.

        ``QueueWorker`` calls this when shutdown arrives after an item was
        claimed but before any Telegram call began, so the queue is never left
        with an orphaned ``processing`` item until the next launch.
        """

        now_utc = _aware(now) or _utcnow()
        async with self._lock:
            async with self._session_factory() as session:
                item = await session.get(QueueItem, claim.item_id)
                if (
                    item is None
                    or item.queue_id != claim.queue_id
                    or item.status != ItemStatus.PROCESSING.value
                ):
                    return False
                item.status = ItemStatus.PENDING.value
                item.attempt_count = max(0, int(item.attempt_count or 0) - 1)
                item.updated_at = now_utc
                await session.commit()
                return True

    async def worker_record_outcome(
        self,
        claim: WorkerClaim,
        outcome: JoinOutcome,
        *,
        now: datetime,
        complete_queue: bool = True,
        pause_queue: bool = False,
        pause_message: str | None = None,
    ) -> WorkerOutcomeResult:
        """Persist one Telegram outcome transactionally with history.

        ``complete_queue=False`` is used during graceful shutdown so an active
        call's outcome is saved while the queue is paused for the next launch.
        """

        now_utc = _aware(now) or _utcnow()
        status = outcome.status if outcome.status in ALL_ITEM_STATUSES else ItemStatus.FAILED.value
        async with self._lock:
            async with self._session_factory() as session:
                queue = await session.get(Queue, claim.queue_id)
                item = await session.get(QueueItem, claim.item_id)
                if (
                    queue is None
                    or item is None
                    or item.queue_id != queue.id
                    or queue.account_id != claim.account_id
                ):
                    return WorkerOutcomeResult(recorded=False)
                account_id = queue.account_id

                label = self._safe_label(item)
                item.status = status
                if outcome.community_id is not None:
                    item.community_id = outcome.community_id
                if outcome.community_username is not None:
                    item.community_username = outcome.community_username
                if outcome.community_title is not None:
                    item.community_title = outcome.community_title
                item.error_code = outcome.error_code
                item.error_message = outcome.error_message
                item.updated_at = now_utc

                if status == ItemStatus.RATE_LIMITED.value:
                    try:
                        seconds = max(1, int(outcome.retry_after_seconds or 0))
                    except (TypeError, ValueError):
                        seconds = 1
                    item.retry_at = now_utc + timedelta(seconds=seconds)
                    item.processed_at = None
                    self._log(
                        session,
                        "item_rate_limited",
                        f"Telegram asked to wait {seconds} seconds before retrying {label}.",
                        account_id=account_id,
                        queue_id=queue.id,
                        queue_item_id=item.id,
                        details={
                            "item_id": item.id,
                            "status": status,
                            "retry_after_seconds": seconds,
                            "retry_at": item.retry_at.isoformat(),
                        },
                    )
                else:
                    item.retry_at = None
                    item.processed_at = now_utc
                    event_type, message = self._outcome_message(label, status, outcome)
                    details: dict[str, Any] = {"item_id": item.id, "status": status}
                    if outcome.error_code is not None:
                        details["error_code"] = outcome.error_code
                    self._log(
                        session,
                        event_type,
                        message,
                        account_id=account_id,
                        queue_id=queue.id,
                        queue_item_id=item.id,
                        details=details,
                    )

                fatal = bool(outcome.fatal_auth)
                completed = False
                if fatal or pause_queue:
                    if queue.status == QueueStatus.RUNNING.value:
                        queue.status = QueueStatus.PAUSED.value
                        queue.paused_at = now_utc
                        queue.updated_at = now_utc
                        if fatal:
                            message = (
                                "Queue paused because Telegram rejected the saved session. "
                                "Reconnect your account, then resume."
                            )
                            reason = outcome.error_code or "auth_error"
                        else:
                            message = pause_message or (
                                "Queue paused because the Telegram connection could not be opened. "
                                "Reconnect your account, then resume."
                            )
                            reason = outcome.error_code or "connection_error"
                        self._log(
                            session,
                            "queue_paused",
                            message,
                            account_id=account_id,
                            queue_id=queue.id,
                            details={"reason": reason},
                        )
                elif complete_queue and queue.status == QueueStatus.RUNNING.value:
                    await session.flush()
                    remaining = int(
                        (
                            await session.execute(
                                select(func.count())
                                .select_from(QueueItem)
                                .where(
                                    QueueItem.queue_id == queue.id,
                                    QueueItem.status.in_(
                                        (
                                            ItemStatus.PENDING.value,
                                            ItemStatus.RATE_LIMITED.value,
                                        )
                                    ),
                                )
                            )
                        ).scalar_one()
                    )
                    if remaining == 0:
                        total = int(
                            (
                                await session.execute(
                                    select(func.count())
                                    .select_from(QueueItem)
                                    .where(QueueItem.queue_id == queue.id)
                                )
                            ).scalar_one()
                        )
                        queue.status = QueueStatus.COMPLETED.value
                        queue.completed_at = now_utc
                        queue.paused_at = None
                        queue.updated_at = now_utc
                        completed = True
                        self._log(
                            session,
                            "queue_completed",
                            f"Queue completed. {total} link(s) finished.",
                            account_id=account_id,
                            queue_id=queue.id,
                            details={"total": total},
                        )

                item_id = item.id
                await session.commit()
                logger.info(
                    "Queue item finished (item_id=%s, status=%s, fatal_auth=%s)",
                    item_id,
                    status,
                    fatal,
                )
                return WorkerOutcomeResult(
                    recorded=True,
                    fatal_auth=fatal,
                    queue_completed=completed,
                )

    @staticmethod
    def _outcome_message(label: str, status: str, outcome: JoinOutcome) -> tuple[str, str]:
        detail = (outcome.error_message or "").strip()
        if status == ItemStatus.JOINED.value:
            return "item_joined", f"Joined {label}."
        if status == ItemStatus.ALREADY_JOINED.value:
            return "item_already_joined", f"Already a member of {label}."
        if status == ItemStatus.APPROVAL_REQUIRED.value:
            return (
                "item_approval_required",
                f"Join request sent for {label}. Administrator approval is required.",
            )
        if status == ItemStatus.INVALID.value:
            message = f"{label} is invalid: {detail}" if detail else f"{label} is invalid."
            return "item_invalid", message[:500]
        if status == ItemStatus.EXPIRED.value:
            message = f"{label} cannot be joined: {detail}" if detail else f"{label} has expired."
            return "item_expired", message[:500]
        message = f"Failed to join {label}: {detail}" if detail else f"Failed to join {label}."
        return "item_failed", message[:500]

    # --------------------------------------------------------------- internals

    @staticmethod
    def _account_condition(account_id: int | None) -> Any:
        if account_id is None:
            return ActivityLog.account_id.is_(None)
        return ActivityLog.account_id == account_id

    @classmethod
    def _history_conditions(
        cls,
        query: str | None,
        event_type: str | None,
        *,
        account_id: int | None = None,
    ) -> list[Any]:
        conditions: list[Any] = [cls._account_condition(account_id)]
        search = (query or "").strip()
        if search:
            escaped = (
                search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            pattern = f"%{escaped}%"
            conditions.append(
                or_(
                    ActivityLog.message.ilike(pattern, escape="\\"),
                    ActivityLog.event_type.ilike(pattern, escape="\\"),
                    func.coalesce(ActivityLog.details_json, "").ilike(pattern, escape="\\"),
                )
            )
        kind = (event_type or "").strip()
        if kind:
            conditions.append(ActivityLog.event_type == kind)
        return conditions

    def _split(self, text: str) -> list[str]:
        try:
            return split_batch(text)
        except LinkParseError as error:
            raise _batch_error(error) from error

    @staticmethod
    def _fingerprint(canonical: str, key: bytes) -> str:
        return link_fingerprint(canonical, key)

    async def _fingerprint_key(self, session: AsyncSession) -> bytes:
        """Return the shared HMAC key without replacing a missing key over data."""

        return await get_fingerprint_key(self._settings, self._key_store, session)

    async def _review_tokens(
        self,
        session: AsyncSession,
        tokens: list[str],
        *,
        account_id: int | None = None,
    ) -> list[_ReviewedToken]:
        key = await self._fingerprint_key(session)
        queue = await self._load_queue(session, account_id)
        existing: set[str] = set()
        if queue is not None:
            existing = set(
                (
                    await session.execute(
                        select(QueueItem.fingerprint).where(QueueItem.queue_id == queue.id)
                    )
                )
                .scalars()
                .all()
            )
        seen: set[str] = set()
        reviewed: list[_ReviewedToken] = []
        for index, token in enumerate(tokens, start=1):
            try:
                parsed = parse_link(token)
            except LinkParseError as error:
                safe_raw = mask_for_display(token)
                entry = LinkReviewEntry(
                    index=index,
                    raw_display=safe_raw,
                    status="invalid",
                    kind=None,
                    display=safe_raw,
                    public_username=None,
                    normalized_url=None,
                    error_code=error.code,
                    error_message=error.message,
                )
                reviewed.append(_ReviewedToken(entry=entry, parsed=None, fingerprint=None))
                continue
            canonical = (
                f"public:{parsed.public_username}"
                if parsed.kind == LinkType.PUBLIC_USERNAME.value
                else f"private:{parsed.invite_hash}"
            )
            fingerprint = self._fingerprint(canonical, key)
            if fingerprint in seen:
                status = "duplicate_batch"
            elif fingerprint in existing:
                status = "duplicate_queue"
            else:
                status = "ready"
            seen.add(fingerprint)
            entry = LinkReviewEntry(
                index=index,
                raw_display=parsed.display,
                status=status,
                kind=parsed.kind,
                display=parsed.display,
                public_username=parsed.public_username,
                normalized_url=parsed.normalized_url,
                error_code=None,
                error_message=None,
            )
            reviewed.append(_ReviewedToken(entry=entry, parsed=parsed, fingerprint=fingerprint))
        return reviewed

    async def _classify_queue_batch(
        self,
        session: AsyncSession,
        account_id: int,
        link_ids: list[int],
    ) -> tuple[list[QueueBatchEntry], dict[int, CollectedLink]]:
        """Classify owned collected links for intelligent batch queueing."""

        requested: list[int] = []
        for raw_id in link_ids:
            try:
                link_id = int(raw_id)
            except (TypeError, ValueError):
                continue
            if link_id <= 0:
                continue
            requested.append(link_id)

        links_by_id: dict[int, CollectedLink] = {}
        if requested:
            rows = (
                await session.execute(
                    select(CollectedLink).where(
                        CollectedLink.account_id == account_id,
                        CollectedLink.id.in_(requested),
                        CollectedLink.removed_at.is_(None),
                    )
                )
            ).scalars()
            links_by_id = {int(link.id): link for link in rows}

        queue = await self._load_queue(session, account_id)
        queued_fingerprints: set[str] = set()
        if queue is not None:
            queued_fingerprints = set(
                (
                    await session.execute(
                        select(QueueItem.fingerprint).where(QueueItem.queue_id == queue.id)
                    )
                )
                .scalars()
                .all()
            )

        entries: list[QueueBatchEntry] = []
        seen_fingerprints: set[str] = set()
        for link_id in requested:
            link = links_by_id.get(link_id)
            if link is None:
                entries.append(
                    QueueBatchEntry(
                        link_id=link_id,
                        display=None,
                        link_type=None,
                        status=None,
                        effective_status=None,
                        access_requirement=None,
                        outcome="missing",
                        eligible=False,
                        requires_approval=False,
                        needs_validation=False,
                    )
                )
                continue
            effective = link.manual_override_status or link.status
            requires_approval = link.access_requirement == AccessRequirement.APPROVAL_REQUIRED.value
            needs_validation = effective == CollectedLinkStatus.PENDING_VALIDATION.value
            already_seen = link.fingerprint in seen_fingerprints
            already_queued = link.fingerprint in queued_fingerprints
            seen_fingerprints.add(link.fingerprint)

            outcome: str
            eligible = False
            if already_seen:
                outcome = "duplicate_batch"
            elif already_queued:
                outcome = "duplicate_queue"
            elif effective == CollectedLinkStatus.ALREADY_MEMBER.value:
                outcome = "already_member"
            elif effective == CollectedLinkStatus.INVALID.value:
                outcome = "invalid"
            elif effective == CollectedLinkStatus.EXPIRED.value:
                outcome = "expired"
            elif effective == CollectedLinkStatus.PENDING_VALIDATION.value:
                outcome = "needs_validation"
            elif effective in {
                CollectedLinkStatus.FAILED.value,
                CollectedLinkStatus.RATE_LIMITED.value,
            }:
                outcome = "unavailable"
            elif effective == CollectedLinkStatus.ACTIVE.value:
                if requires_approval:
                    outcome = "approval_required"
                else:
                    outcome = "eligible"
                eligible = True
            elif effective in {
                CollectedLinkStatus.APPROVAL_PENDING.value,
                CollectedLinkStatus.JOINED.value,
            }:
                outcome = "already_queued"
            else:
                outcome = "needs_validation"

            entries.append(
                QueueBatchEntry(
                    link_id=link_id,
                    display=self._link_label(link),
                    link_type=link.link_type,
                    status=link.status,
                    effective_status=effective,
                    access_requirement=link.access_requirement,
                    outcome=outcome,
                    eligible=eligible,
                    requires_approval=requires_approval and eligible,
                    needs_validation=needs_validation,
                )
            )
        return entries, links_by_id

    @staticmethod
    def _batch_summary(entries: list[QueueBatchEntry]) -> dict[str, int]:
        summary = {
            "total": len(entries),
            "eligible": 0,
            "added": 0,
            "approval_required": 0,
            "already_member": 0,
            "invalid": 0,
            "expired": 0,
            "unavailable": 0,
            "needs_validation": 0,
            "duplicate_batch": 0,
            "duplicate_queue": 0,
            "missing": 0,
            "already_queued": 0,
        }
        for entry in entries:
            if entry.eligible:
                summary["eligible"] += 1
                if entry.requires_approval:
                    summary["approval_required"] += 1
            if entry.added:
                summary["added"] += 1
            if entry.outcome in summary and not entry.eligible:
                summary[entry.outcome] += 1
            elif entry.outcome == "already_queued":
                summary["already_queued"] += 1
        return summary

    def _link_label(self, link: CollectedLink) -> str:
        if link.link_type == LinkType.PUBLIC_USERNAME.value and link.public_username:
            return f"t.me/{link.public_username}"
        if link.invite_url_encrypted:
            try:
                secret_url = self._cipher.decrypt(
                    link.invite_url_encrypted,
                    purpose=INVITE_URL_PURPOSE,
                )
                suffix = secret_url[-4:] if len(secret_url) >= 4 else ""
                return f"t.me/+••••{suffix}"
            except SecretStorageError:
                return "private invite"
        return "private invite"

    @staticmethod
    def _complete_empty_queue(queue: Queue, now: datetime) -> None:
        """Mark a queue completed when its last item is gone.

        A completed queue that later loses its last item returns to ``idle`` so
        the UI does not show an empty completed queue. Active queues that lose
        their last item via removal finish instead of staying active forever.
        """

        if queue.status == QueueStatus.COMPLETED.value:
            queue.status = QueueStatus.IDLE.value
            queue.completed_at = None
            queue.paused_at = None
            queue.stopped_at = None
            queue.updated_at = now
        elif queue.status in {
            QueueStatus.RUNNING.value,
            QueueStatus.PAUSED.value,
            QueueStatus.STOPPED.value,
        }:
            queue.status = QueueStatus.COMPLETED.value
            queue.completed_at = now
            queue.paused_at = None
            queue.updated_at = now

    @staticmethod
    def _preview_summary(entries: list[LinkReviewEntry]) -> dict[str, int]:
        summary = {
            "total": len(entries),
            "ready": 0,
            "duplicate_batch": 0,
            "duplicate_queue": 0,
            "invalid": 0,
        }
        for entry in entries:
            if entry.status in summary:
                summary[entry.status] += 1
        return summary

    @staticmethod
    def _add_summary(entries: list[LinkReviewEntry]) -> dict[str, int]:
        summary = {
            "total": len(entries),
            "added": 0,
            "duplicate_batch": 0,
            "duplicate_queue": 0,
            "invalid": 0,
        }
        for entry in entries:
            if entry.status in summary:
                summary[entry.status] += 1
        return summary

    async def _load_queue(
        self,
        session: AsyncSession,
        account_id: int | None = None,
    ) -> Queue | None:
        if account_id is None:
            statement = select(Queue).where(Queue.account_id.is_(None))
        else:
            statement = select(Queue).where(Queue.account_id == account_id)
        return (
            await session.execute(statement.order_by(Queue.id.asc()).limit(1))
        ).scalar_one_or_none()

    async def _require_queue(
        self,
        session: AsyncSession,
        account_id: int | None = None,
    ) -> Queue:
        queue = await self._load_queue(session, account_id)
        if queue is None:
            raise QueueError(
                "queue_empty",
                "There is no queue yet.",
                "Add Telegram links first, then start the queue.",
                http_status=409,
            )
        return queue

    async def _require_item(
        self,
        session: AsyncSession,
        item_id: int,
        account_id: int | None = None,
    ) -> tuple[Queue, QueueItem]:
        queue = await self._require_queue(session, account_id)
        item = await session.get(QueueItem, item_id)
        if item is None or item.queue_id != queue.id:
            raise QueueError(
                "item_not_found",
                "That queue item no longer exists.",
                "Refresh the queue and try again.",
                http_status=404,
            )
        return queue, item

    async def _state(
        self,
        session: AsyncSession,
        account_id: int | None = None,
    ) -> QueueState:
        queue = await self._load_queue(session, account_id)
        counts = _empty_counts()
        if queue is None:
            return QueueState(queue=None, items=[], counts=counts, total=0)

        items = list(
            (
                await session.execute(
                    select(QueueItem)
                    .where(QueueItem.queue_id == queue.id)
                    .order_by(QueueItem.position.asc(), QueueItem.id.asc())
                )
            )
            .scalars()
            .all()
        )
        snapshots: list[QueueItemSnapshot] = []
        for item in items:
            counts[item.status] = counts.get(item.status, 0) + 1
            snapshots.append(
                QueueItemSnapshot(
                    id=item.id,
                    queue_id=item.queue_id,
                    position=item.position,
                    link_type=item.link_type,
                    display=self._item_label(item),
                    public_username=item.public_username,
                    normalized_url=(
                        item.normalized_url
                        if item.link_type == LinkType.PUBLIC_USERNAME.value
                        else None
                    ),
                    community_id=item.community_id,
                    community_username=item.community_username,
                    community_title=item.community_title,
                    status=item.status,
                    error_code=item.error_code,
                    error_message=item.error_message,
                    retry_at=_aware(item.retry_at),
                    attempt_count=item.attempt_count,
                    created_at=_aware(item.created_at) or item.created_at,
                    updated_at=_aware(item.updated_at) or item.updated_at,
                    processed_at=_aware(item.processed_at),
                    collected_link_id=item.collected_link_id,
                    batch_number=item.batch_number,
                    batch_position=item.batch_position,
                )
            )
        info = QueueInfo(
            id=queue.id,
            name=queue.name,
            status=queue.status,
            created_at=_aware(queue.created_at) or queue.created_at,
            updated_at=_aware(queue.updated_at) or queue.updated_at,
            started_at=_aware(queue.started_at),
            paused_at=_aware(queue.paused_at),
            stopped_at=_aware(queue.stopped_at),
            completed_at=_aware(queue.completed_at),
            account_id=queue.account_id,
        )
        return QueueState(queue=info, items=snapshots, counts=counts, total=len(snapshots))

    def _item_label(self, item: QueueItem) -> str:
        if item.link_type == LinkType.PUBLIC_USERNAME.value and item.public_username:
            return f"t.me/{item.public_username}"
        if item.invite_url_encrypted:
            try:
                secret_url = self._cipher.decrypt(
                    item.invite_url_encrypted,
                    purpose=INVITE_URL_PURPOSE,
                )
                suffix = secret_url[-4:] if len(secret_url) >= 4 else ""
                return f"t.me/+••••{suffix}"
            except SecretStorageError:
                return "private invite"
        return "private invite"

    def _safe_label(self, item: QueueItem) -> str:
        try:
            return self._item_label(item)
        except Exception:
            return "private invite"

    def _history_event(self, row: ActivityLog) -> HistoryEvent:
        details: dict[str, Any] | None = None
        if row.details_json:
            try:
                parsed = json.loads(row.details_json)
                if isinstance(parsed, dict):
                    details = parsed
            except (ValueError, TypeError):
                details = None
        return HistoryEvent(
            id=row.id,
            event_type=row.event_type,
            queue_id=row.queue_id,
            queue_item_id=row.queue_item_id,
            message=row.message,
            details=details,
            created_at=_aware(row.created_at) or row.created_at,
            account_id=row.account_id,
        )

    @staticmethod
    def _log(
        session: AsyncSession,
        event_type: str,
        message: str,
        *,
        account_id: int | None = None,
        queue_id: int | None = None,
        queue_item_id: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        session.add(
            ActivityLog(
                event_type=event_type,
                queue_id=queue_id,
                queue_item_id=queue_item_id,
                account_id=account_id,
                message=message,
                details_json=(
                    json.dumps(details, separators=(",", ":"), sort_keys=True)
                    if details is not None
                    else None
                ),
                created_at=_utcnow(),
            )
        )
