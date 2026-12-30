"""Account-scoped collected Telegram links.

V2 keeps a link library per account. Links are collected from pasted message
text, deduplicated per account, validated read-only against Telegram, and
soft-removed without destroying queue/history references.

Private invitations stay encrypted with the same AES-GCM purpose used by V1
queue items so migrated rows remain decryptable. Only the authenticated main
process can resolve a link to its plaintext URL for clipboard copy.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models.activity_log import ActivityLog
from app.models.collected_link import CollectedLink
from app.models.enums import AccessRequirement, CollectedLinkStatus, LinkType
from app.services.account_scope import AccountScopeError, require_account
from app.services.link_keys import (
    INVITE_URL_PURPOSE,
    get_fingerprint_key,
    link_fingerprint,
)
from app.services.link_parser import (
    LinkParseError,
    ParsedLink,
    extract_links,
    mask_for_display,
    parse_link,
)
from app.services.session_crypto import (
    ProtectedKeyStore,
    SecretCipher,
    SecretStorageError,
)
from app.services.telegram_auth_service import TelegramAuthError, TelegramAuthService
from app.telegram.join_engine import (
    LinkInspection,
    inspect_private_invite,
    inspect_public_link,
)

logger = logging.getLogger("telejoin.links")

ALL_COLLECTED_STATUSES = tuple(status.value for status in CollectedLinkStatus)
ALL_ACCESS_REQUIREMENTS = tuple(value.value for value in AccessRequirement)
MAX_OVERRIDE_NOTE_LENGTH = 500


class LinkServiceError(Exception):
    """A safe, structured link-library error for the API and UI."""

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
class CollectedLinkSnapshot:
    id: int
    account_id: int
    link_type: str
    display: str
    public_username: str | None
    normalized_url: str | None
    original_url: str | None
    community_id: int | None
    community_name: str | None
    community_username: str | None
    access_requirement: str
    status: str
    effective_status: str
    manual_override_status: str | None
    manual_override_note: str | None
    manual_override_at: datetime | None
    last_validated_at: datetime | None
    validation_evidence_code: str | None
    validation_evidence_message: str | None
    added_at: datetime
    updated_at: datetime
    removed_at: datetime | None


@dataclass(frozen=True)
class CollectedLinkPage:
    links: list[CollectedLinkSnapshot]
    total: int
    limit: int
    offset: int
    counts: dict[str, int]


@dataclass(frozen=True)
class CollectedLinkReview:
    index: int
    status: str
    link_id: int | None
    link_type: str | None
    display: str
    raw_display: str
    public_username: str | None
    normalized_url: str | None
    error_code: str | None
    error_message: str | None


@dataclass(frozen=True)
class CollectedLinkPreview:
    entries: list[CollectedLinkReview]
    summary: dict[str, int]


@dataclass(frozen=True)
class CollectedLinkAddResult:
    entries: list[CollectedLinkReview]
    summary: dict[str, int]


@dataclass(frozen=True)
class LinkCopyResult:
    link_id: int
    link_type: str
    url: str


@dataclass(frozen=True)
class _ReviewedLink:
    entry: CollectedLinkReview
    parsed: ParsedLink | None
    fingerprint: str | None
    raw: str | None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _effective_status(link: CollectedLink) -> str:
    return link.manual_override_status or link.status


def _batch_error(error: LinkParseError) -> LinkServiceError:
    hints = {
        "empty_input": "Paste message text containing at least one Telegram link.",
        "no_links_found": (
            "Copy a message that contains a t.me/username, t.me/+invite, or tg:// link."
        ),
        "too_many_links": "Split the text into batches of 50 or fewer links.",
    }
    return LinkServiceError(
        error.code,
        error.message,
        hints.get(
            error.code,
            "Only public t.me usernames and private t.me/+invite links are supported.",
        ),
        http_status=400,
    )


class CollectedLinkService:
    """Per-account link library: extraction, copy, validation, overrides."""

    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        telegram_auth: TelegramAuthService | None = None,
        key_store: ProtectedKeyStore | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._telegram_auth = telegram_auth
        self._key_store = key_store or ProtectedKeyStore(settings.session_key_path)
        self._cipher = SecretCipher(self._key_store)
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ reads

    async def list_links(
        self,
        account_id: int,
        *,
        status: str | None = None,
        access_requirement: str | None = None,
        search: str | None = None,
        include_removed: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> CollectedLinkPage:
        if status is not None and status not in ALL_COLLECTED_STATUSES:
            raise LinkServiceError(
                "invalid_status",
                "Unknown link status filter.",
                "Refresh the Links page and try again.",
                http_status=400,
            )
        if (
            access_requirement is not None
            and access_requirement not in ALL_ACCESS_REQUIREMENTS
        ):
            raise LinkServiceError(
                "invalid_access_requirement",
                "Unknown access requirement filter.",
                "Refresh the Links page and try again.",
                http_status=400,
            )
        async with self._lock:
            async with self._session_factory() as session:
                await require_account(session, account_id)
                base_conditions: list[Any] = [CollectedLink.account_id == account_id]
                if not include_removed:
                    base_conditions.append(CollectedLink.removed_at.is_(None))
                conditions = list(base_conditions)
                effective = func.coalesce(
                    CollectedLink.manual_override_status,
                    CollectedLink.status,
                )
                if status:
                    conditions.append(effective == status)
                if access_requirement:
                    conditions.append(CollectedLink.access_requirement == access_requirement)
                cleaned_search = (search or "").strip()
                if cleaned_search:
                    escaped = (
                        cleaned_search.replace("\\", "\\\\")
                        .replace("%", "\\%")
                        .replace("_", "\\_")
                    )
                    pattern = f"%{escaped}%"
                    conditions.append(
                        or_(
                            func.coalesce(CollectedLink.public_username, "").ilike(
                                pattern, escape="\\"
                            ),
                            func.coalesce(CollectedLink.normalized_url, "").ilike(
                                pattern, escape="\\"
                            ),
                            func.coalesce(CollectedLink.original_url, "").ilike(
                                pattern, escape="\\"
                            ),
                            func.coalesce(CollectedLink.community_name, "").ilike(
                                pattern, escape="\\"
                            ),
                            func.coalesce(CollectedLink.community_username, "").ilike(
                                pattern, escape="\\"
                            ),
                        )
                    )

                total = int(
                    (
                        await session.execute(
                            select(func.count())
                            .select_from(CollectedLink)
                            .where(*conditions)
                        )
                    ).scalar_one()
                )
                rows = list(
                    (
                        await session.execute(
                            select(CollectedLink)
                            .where(*conditions)
                            .order_by(CollectedLink.added_at.desc(), CollectedLink.id.desc())
                            .limit(limit)
                            .offset(offset)
                        )
                    )
                    .scalars()
                    .all()
                )
                counts = {value: 0 for value in ALL_COLLECTED_STATUSES}
                count_rows = (
                    await session.execute(
                        select(effective, func.count())
                        .select_from(CollectedLink)
                        .where(*base_conditions)
                        .group_by(effective)
                    )
                ).all()
                for key, count in count_rows:
                    if key in counts:
                        counts[key] = int(count)
                return CollectedLinkPage(
                    links=[self._snapshot(link) for link in rows],
                    total=total,
                    limit=limit,
                    offset=offset,
                    counts=counts,
                )

    async def get_link(self, account_id: int, link_id: int) -> CollectedLinkSnapshot:
        async with self._lock:
            async with self._session_factory() as session:
                await require_account(session, account_id)
                link = await self._require_link(session, account_id, link_id)
                return self._snapshot(link)

    async def resolve_copy(self, account_id: int, link_id: int) -> LinkCopyResult:
        """Resolve one owned link to plaintext for main-process clipboard copy."""

        async with self._lock:
            async with self._session_factory() as session:
                await require_account(session, account_id)
                link = await self._require_link(session, account_id, link_id)
                if link.link_type == LinkType.PRIVATE_INVITE.value:
                    if not link.invite_url_encrypted:
                        raise SecretStorageError("Private invitation is missing")
                    url = self._cipher.decrypt(
                        link.invite_url_encrypted,
                        purpose=INVITE_URL_PURPOSE,
                    )
                else:
                    url = link.original_url or link.normalized_url
                    if not url and link.public_username:
                        url = f"https://t.me/{link.public_username}"
                    if not url:
                        raise LinkServiceError(
                            "link_unavailable",
                            "This link has no copyable URL.",
                            "Remove the link and collect it again.",
                            http_status=409,
                        )
                return LinkCopyResult(
                    link_id=link.id,
                    link_type=link.link_type,
                    url=url,
                )

    # --------------------------------------------------------------- collection

    async def extract_preview(self, account_id: int, text: str) -> CollectedLinkPreview:
        """Extract and review links without changing the account library."""

        tokens = self._extract(text)
        async with self._lock:
            async with self._session_factory() as session:
                await require_account(session, account_id)
                reviewed = await self._review_tokens(session, account_id, tokens)
                entries = [item.entry for item in reviewed]
                return CollectedLinkPreview(
                    entries=entries,
                    summary=self._preview_summary(entries),
                )

    async def add_links(self, account_id: int, text: str) -> CollectedLinkAddResult:
        """Collect extracted links for one account."""

        tokens = self._extract(text)
        async with self._lock:
            async with self._session_factory() as session:
                await require_account(session, account_id, writable=True)
                reviewed = await self._review_tokens(session, account_id, tokens)
                addable = [item for item in reviewed if item.entry.status == "ready"]
                entries: list[CollectedLinkReview] = []

                if not addable:
                    entries = [item.entry for item in reviewed]
                    return CollectedLinkAddResult(
                        entries=entries,
                        summary=self._add_summary(entries),
                    )

                key = await self._fingerprint_key(session)
                existing_by_fingerprint = {
                    link.fingerprint: link
                    for link in (
                        await session.execute(
                            select(CollectedLink).where(
                                CollectedLink.account_id == account_id,
                                CollectedLink.fingerprint.in_(
                                    [item.fingerprint for item in addable if item.fingerprint]
                                ),
                            )
                        )
                    )
                    .scalars()
                    .all()
                }
                now = _utcnow()
                added_ids: list[int] = []
                entries_by_index: dict[int, CollectedLinkReview] = {}

                for item in addable:
                    assert item.parsed is not None and item.fingerprint is not None
                    parsed = item.parsed
                    raw = item.raw or item.entry.raw_display
                    existing = existing_by_fingerprint.get(item.fingerprint)
                    if existing is not None and existing.removed_at is None:
                        entries_by_index[item.entry.index] = CollectedLinkReview(
                            **{**item.entry.__dict__, "status": "duplicate_library"}
                        )
                        continue

                    is_private = parsed.kind == LinkType.PRIVATE_INVITE.value
                    encrypted: str | None = None
                    original_url: str | None = None
                    if is_private:
                        secret_url = parsed.secret_invite_url
                        if secret_url is None:
                            raise LinkServiceError(
                                "invalid_link",
                                "This private invite link could not be prepared.",
                                "Paste the complete invite link and try again.",
                            )
                        encrypted = self._cipher.encrypt(
                            secret_url,
                            purpose=INVITE_URL_PURPOSE,
                        )
                    else:
                        original_url = raw.strip()

                    if existing is not None:
                        link = existing
                        link.link_type = parsed.kind
                        link.original_url = original_url
                        link.normalized_url = parsed.normalized_url
                        link.public_username = parsed.public_username
                        link.invite_url_encrypted = encrypted
                        link.community_id = None
                        link.community_name = None
                        link.community_username = None
                        link.access_requirement = AccessRequirement.UNKNOWN.value
                        link.status = CollectedLinkStatus.PENDING_VALIDATION.value
                        link.manual_override_status = None
                        link.manual_override_note = None
                        link.manual_override_at = None
                        link.last_validated_at = None
                        link.validation_evidence_code = None
                        link.validation_evidence_message = None
                        link.added_at = now
                        link.updated_at = now
                        link.removed_at = None
                    else:
                        link = CollectedLink(
                            account_id=account_id,
                            link_type=parsed.kind,
                            fingerprint=item.fingerprint,
                            original_url=original_url,
                            normalized_url=parsed.normalized_url,
                            public_username=parsed.public_username,
                            invite_url_encrypted=encrypted,
                            access_requirement=AccessRequirement.UNKNOWN.value,
                            status=CollectedLinkStatus.PENDING_VALIDATION.value,
                            added_at=now,
                            updated_at=now,
                        )
                        session.add(link)
                        await session.flush()
                    added_ids.append(int(link.id))
                    entries_by_index[item.entry.index] = CollectedLinkReview(
                        **{
                            **item.entry.__dict__,
                            "status": "added",
                            "link_id": int(link.id),
                        }
                    )

                final_entries = [
                    entries_by_index.get(item.entry.index, item.entry)
                    for item in reviewed
                ]
                summary = self._add_summary(final_entries)
                self._log(
                    session,
                    account_id,
                    "links_added",
                    (
                        f"Collected {summary['added']} link(s) "
                        f"({summary['duplicate_library'] + summary['duplicate_batch']} "
                        f"duplicate(s), {summary['invalid']} invalid skipped)."
                    ),
                    details={
                        "added": summary["added"],
                        "duplicate_library": summary["duplicate_library"],
                        "duplicate_batch": summary["duplicate_batch"],
                        "invalid": summary["invalid"],
                        "link_ids": added_ids,
                    },
                )
                await session.commit()
                logger.info(
                    "Collected links added (account_id=%s, added=%s, duplicates=%s, invalid=%s)",
                    account_id,
                    summary["added"],
                    summary["duplicate_library"] + summary["duplicate_batch"],
                    summary["invalid"],
                )
                return CollectedLinkAddResult(entries=final_entries, summary=summary)

    async def validate_link(
        self,
        account_id: int,
        link_id: int,
    ) -> CollectedLinkSnapshot:
        """Inspect one link against Telegram without joining it."""

        async with self._lock:
            async with self._session_factory() as session:
                await require_account(session, account_id, writable=True)
                link = await self._require_link(session, account_id, link_id)
                link_type = link.link_type
                public_username = link.public_username
                if link_type == LinkType.PRIVATE_INVITE.value:
                    if not link.invite_url_encrypted:
                        raise SecretStorageError("Private invitation is missing")
                    invite_url = self._cipher.decrypt(
                        link.invite_url_encrypted,
                        purpose=INVITE_URL_PURPOSE,
                    )
                else:
                    invite_url = None

        auth = self._telegram_auth
        if auth is None:
            raise LinkServiceError(
                "backend_unavailable",
                "The local Telegram service is not ready.",
                "Wait for the local service to finish starting, then retry.",
                http_status=503,
            )
        try:
            client = await auth.open_background_client(account_id)
        except TelegramAuthError as error:
            raise LinkServiceError(
                error.code,
                error.message,
                error.hint,
                http_status=error.http_status,
                retry_after=error.retry_after,
            ) from error
        try:
            if link_type == LinkType.PUBLIC_USERNAME.value:
                inspection = await inspect_public_link(client, public_username or "")
            else:
                inspection = await inspect_private_invite(client, invite_url or "")
        finally:
            try:
                await client.disconnect()
            except Exception as error:
                logger.warning(
                    "Link validation client disconnect failed (%s)",
                    type(error).__name__,
                )

        async with self._lock:
            async with self._session_factory() as session:
                link = await self._require_link(session, account_id, link_id)
                now = _utcnow()
                self._apply_inspection(link, inspection, now)
                display = self._display(link)
                message = f"Validated {display}: {inspection.status}."
                if inspection.evidence_code:
                    message = (
                        f"Validated {display}: {inspection.status} "
                        f"({inspection.evidence_code})."
                    )
                self._log(
                    session,
                    account_id,
                    "link_validated",
                    message[:500],
                    details={
                        "link_id": link.id,
                        "status": inspection.status,
                        "access_requirement": inspection.access_requirement,
                        "evidence_code": inspection.evidence_code,
                    },
                )
                await session.commit()
                snapshot = self._snapshot(link)
        if inspection.fatal_auth:
            try:
                await auth.mark_unauthorized(account_id)
            except Exception as error:
                logger.warning(
                    "Could not mark Telegram account unauthorized (%s)",
                    type(error).__name__,
                )
        return snapshot

    async def update_override(
        self,
        account_id: int,
        link_id: int,
        *,
        status: str | None,
        note: str | None,
    ) -> CollectedLinkSnapshot:
        """Set or clear a manual status override with an optional note."""

        if status is not None and status not in ALL_COLLECTED_STATUSES:
            raise LinkServiceError(
                "invalid_status",
                "Unknown manual link status.",
                "Choose a valid link status and try again.",
                http_status=400,
            )
        cleaned_note = (note or "").strip()
        if len(cleaned_note) > MAX_OVERRIDE_NOTE_LENGTH:
            raise LinkServiceError(
                "note_too_long",
                "The override note is too long.",
                f"Keep the note under {MAX_OVERRIDE_NOTE_LENGTH} characters.",
                http_status=400,
            )
        async with self._lock:
            async with self._session_factory() as session:
                await require_account(session, account_id, writable=True)
                link = await self._require_link(session, account_id, link_id)
                now = _utcnow()
                if status is None:
                    link.manual_override_status = None
                    link.manual_override_note = None
                    link.manual_override_at = None
                else:
                    link.manual_override_status = status
                    link.manual_override_note = cleaned_note or None
                    link.manual_override_at = now
                link.updated_at = now
                display = self._display(link)
                action = "cleared" if status is None else f"set to {status}"
                self._log(
                    session,
                    account_id,
                    "link_override",
                    f"Manual status for {display} was {action}.",
                    details={
                        "link_id": link.id,
                        "override_status": status,
                        "has_note": bool(cleaned_note) and status is not None,
                    },
                )
                await session.commit()
                return self._snapshot(link)

    async def remove_link(self, account_id: int, link_id: int) -> CollectedLinkSnapshot:
        """Soft-remove a collected link while retaining queue/history data."""

        async with self._lock:
            async with self._session_factory() as session:
                await require_account(session, account_id, writable=True)
                link = await self._require_link(session, account_id, link_id)
                now = _utcnow()
                link.removed_at = now
                link.updated_at = now
                display = self._display(link)
                self._log(
                    session,
                    account_id,
                    "link_removed",
                    f"Removed {display} from the link library.",
                    details={"link_id": link.id},
                )
                await session.commit()
                return self._snapshot(link)

    # --------------------------------------------------------------- internals

    def _extract(self, text: str) -> list[str]:
        try:
            return extract_links(text)
        except LinkParseError as error:
            raise _batch_error(error) from error

    async def _fingerprint_key(self, session: AsyncSession) -> bytes:
        return await get_fingerprint_key(self._settings, self._key_store, session)

    async def _review_tokens(
        self,
        session: AsyncSession,
        account_id: int,
        tokens: list[str],
    ) -> list[_ReviewedLink]:
        key = await self._fingerprint_key(session)
        parsed_entries: list[tuple[int, str, ParsedLink | None, str | None, str | None]] = []
        fingerprints: list[str] = []
        for index, token in enumerate(tokens, start=1):
            try:
                parsed = parse_link(token)
            except LinkParseError as error:
                safe_raw = mask_for_display(token)
                parsed_entries.append((index, token, None, None, None))
                # Invalid entries are built directly below with their error.
                parsed_entries[-1] = (index, token, None, error.code, error.message)
                continue
            canonical = (
                f"public:{parsed.public_username}"
                if parsed.kind == LinkType.PUBLIC_USERNAME.value
                else f"private:{parsed.invite_hash}"
            )
            fingerprint = link_fingerprint(canonical, key)
            parsed_entries.append((index, token, parsed, fingerprint, None))
            fingerprints.append(fingerprint)

        existing: set[str] = set()
        if fingerprints:
            existing = set(
                (
                    await session.execute(
                        select(CollectedLink.fingerprint).where(
                            CollectedLink.account_id == account_id,
                            CollectedLink.removed_at.is_(None),
                            CollectedLink.fingerprint.in_(fingerprints),
                        )
                    )
                )
                .scalars()
                .all()
            )

        seen: set[str] = set()
        reviewed: list[_ReviewedLink] = []
        for index, token, parsed, marker, message in parsed_entries:
            if parsed is None:
                safe_raw = mask_for_display(token)
                entry = CollectedLinkReview(
                    index=index,
                    status="invalid",
                    link_id=None,
                    link_type=None,
                    display=safe_raw,
                    raw_display=safe_raw,
                    public_username=None,
                    normalized_url=None,
                    error_code=marker,
                    error_message=message,
                )
                reviewed.append(
                    _ReviewedLink(entry=entry, parsed=None, fingerprint=None, raw=token)
                )
                continue
            fingerprint = marker
            assert fingerprint is not None
            if fingerprint in seen:
                status = "duplicate_batch"
            elif fingerprint in existing:
                status = "duplicate_library"
            else:
                status = "ready"
            seen.add(fingerprint)
            entry = CollectedLinkReview(
                index=index,
                status=status,
                link_id=None,
                link_type=parsed.kind,
                display=parsed.display,
                raw_display=parsed.display,
                public_username=parsed.public_username,
                normalized_url=parsed.normalized_url,
                error_code=None,
                error_message=None,
            )
            reviewed.append(
                _ReviewedLink(
                    entry=entry,
                    parsed=parsed,
                    fingerprint=fingerprint,
                    raw=token,
                )
            )
        return reviewed

    async def _require_link(
        self,
        session: AsyncSession,
        account_id: int,
        link_id: int,
    ) -> CollectedLink:
        link = await session.get(CollectedLink, link_id)
        if (
            link is None
            or link.account_id != account_id
            or link.removed_at is not None
        ):
            raise LinkServiceError(
                "link_not_found",
                "That collected link no longer exists.",
                "Refresh the Links page and try again.",
                http_status=404,
            )
        return link

    @staticmethod
    def _preview_summary(entries: list[CollectedLinkReview]) -> dict[str, int]:
        summary = {
            "total": len(entries),
            "ready": 0,
            "duplicate_library": 0,
            "duplicate_batch": 0,
            "invalid": 0,
        }
        for entry in entries:
            if entry.status in summary:
                summary[entry.status] += 1
        return summary

    @staticmethod
    def _add_summary(entries: list[CollectedLinkReview]) -> dict[str, int]:
        summary = {
            "total": len(entries),
            "added": 0,
            "duplicate_library": 0,
            "duplicate_batch": 0,
            "invalid": 0,
        }
        for entry in entries:
            if entry.status in summary:
                summary[entry.status] += 1
        return summary

    @staticmethod
    def _apply_inspection(
        link: CollectedLink,
        inspection: LinkInspection,
        now: datetime,
    ) -> None:
        status = (
            inspection.status
            if inspection.status in ALL_COLLECTED_STATUSES
            else CollectedLinkStatus.FAILED.value
        )
        access = (
            inspection.access_requirement
            if inspection.access_requirement in ALL_ACCESS_REQUIREMENTS
            else AccessRequirement.UNKNOWN.value
        )
        link.status = status
        link.access_requirement = access
        if inspection.community_id is not None:
            link.community_id = inspection.community_id
        if inspection.community_username is not None:
            link.community_username = inspection.community_username
        if inspection.community_title is not None:
            link.community_name = inspection.community_title
        link.last_validated_at = now
        link.validation_evidence_code = inspection.evidence_code
        evidence = (inspection.evidence_message or "").strip()
        link.validation_evidence_message = evidence[:500] if evidence else None
        link.updated_at = now

    def _display(self, link: CollectedLink) -> str:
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

    def _snapshot(self, link: CollectedLink) -> CollectedLinkSnapshot:
        is_public = link.link_type == LinkType.PUBLIC_USERNAME.value
        return CollectedLinkSnapshot(
            id=link.id,
            account_id=link.account_id,
            link_type=link.link_type,
            display=self._display(link),
            public_username=link.public_username if is_public else None,
            normalized_url=link.normalized_url if is_public else None,
            original_url=link.original_url if is_public else None,
            community_id=link.community_id,
            community_name=link.community_name,
            community_username=link.community_username,
            access_requirement=link.access_requirement,
            status=link.status,
            effective_status=_effective_status(link),
            manual_override_status=link.manual_override_status,
            manual_override_note=link.manual_override_note,
            manual_override_at=_aware(link.manual_override_at),
            last_validated_at=_aware(link.last_validated_at),
            validation_evidence_code=link.validation_evidence_code,
            validation_evidence_message=link.validation_evidence_message,
            added_at=_aware(link.added_at) or link.added_at,
            updated_at=_aware(link.updated_at) or link.updated_at,
            removed_at=_aware(link.removed_at),
        )

    @staticmethod
    def _log(
        session: AsyncSession,
        account_id: int,
        event_type: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        session.add(
            ActivityLog(
                event_type=event_type,
                queue_id=None,
                queue_item_id=None,
                account_id=account_id,
                message=message[:500],
                details_json=(
                    json.dumps(details, separators=(",", ":"), sort_keys=True)
                    if details is not None
                    else None
                ),
                created_at=_utcnow(),
            )
        )
