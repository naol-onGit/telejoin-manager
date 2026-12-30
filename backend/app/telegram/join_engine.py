"""Telethon peer resolution, membership checks, and join outcomes.

Every function here returns a safe :class:`JoinOutcome`; exceptions from
Telethon are translated into the persistent item statuses without ever
placing invite hashes, session material, or raw API errors into messages.
No Telegram connection is created here: callers pass a connected Telethon
client (or a protocol-compatible fake in tests).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from telethon import errors, types
from telethon.tl.functions.channels import GetParticipantRequest, JoinChannelRequest
from telethon.tl.functions.messages import (
    CheckChatInviteRequest,
    GetFullChatRequest,
    ImportChatInviteRequest,
)
from telethon.tl.types import InputPeerSelf

from app.services.link_parser import LinkParseError, parse_link

FATAL_AUTH_CODES = frozenset({"session_revoked", "session_conflict", "account_unavailable"})


@dataclass(frozen=True)
class LinkInspection:
    """Read-only link inspection result for collected-link validation."""

    status: str
    access_requirement: str = "unknown"
    community_id: int | None = None
    community_username: str | None = None
    community_title: str | None = None
    evidence_code: str | None = None
    evidence_message: str | None = None
    retry_after_seconds: int | None = None
    fatal_auth: bool = False


@dataclass(frozen=True)
class JoinOutcome:
    """Result of one link attempt, ready to be persisted by the queue."""

    status: str
    community_id: int | None = None
    community_username: str | None = None
    community_title: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    retry_after_seconds: int | None = None
    fatal_auth: bool = False


@dataclass(frozen=True)
class _Community:
    id: int | None = None
    username: str | None = None
    title: str | None = None


def _clean_text(value: Any, max_length: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    return cleaned[:max_length]


def _clean_id(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value <= 0:
        return None
    return value


def _community_from_entity(entity: Any) -> _Community:
    if not isinstance(entity, (types.Channel, types.Chat)):
        return _Community(title=_clean_text(getattr(entity, "title", None), 255))
    return _Community(
        id=_clean_id(getattr(entity, "id", None)),
        username=_clean_text(getattr(entity, "username", None), 64),
        title=_clean_text(getattr(entity, "title", None), 255),
    )


def _merge(base: _Community, extra: _Community) -> _Community:
    return _Community(
        id=extra.id if extra.id is not None else base.id,
        username=extra.username if extra.username is not None else base.username,
        title=extra.title if extra.title is not None else base.title,
    )


def _outcome(
    status: str,
    community: _Community | None = None,
    *,
    error_code: str | None = None,
    error_message: str | None = None,
    retry_after_seconds: int | None = None,
    fatal_auth: bool = False,
) -> JoinOutcome:
    info = community or _Community()
    return JoinOutcome(
        status=status,
        community_id=info.id,
        community_username=info.username,
        community_title=info.title,
        error_code=error_code,
        error_message=error_message,
        retry_after_seconds=retry_after_seconds,
        fatal_auth=fatal_auth,
    )


def _flood_wait(error: errors.FloodWaitError, community: _Community | None) -> JoinOutcome:
    try:
        seconds = max(0, int(getattr(error, "seconds", 0) or 0))
    except (TypeError, ValueError):
        seconds = 0
    return _outcome(
        "rate_limited",
        community,
        error_code="flood_wait",
        error_message=f"Telegram asked to wait {seconds} seconds before trying again.",
        retry_after_seconds=seconds,
    )


def map_exception(error: BaseException, community: _Community | None = None) -> JoinOutcome:
    """Translate Telethon/transport errors into safe item outcomes."""

    if isinstance(error, errors.FloodWaitError):
        return _flood_wait(error, community)
    if isinstance(error, errors.UserAlreadyParticipantError):
        return _outcome("already_joined", community)
    if isinstance(error, errors.InviteRequestSentError):
        return _outcome(
            "approval_required",
            community,
            error_code="approval_required",
            error_message="Join request sent. An administrator must approve it.",
        )
    if isinstance(error, (errors.UsernameNotOccupiedError, errors.UsernameInvalidError)):
        return _outcome(
            "invalid",
            community,
            error_code="username_not_found",
            error_message="This public username could not be found on Telegram.",
        )
    if isinstance(error, ValueError):
        return _outcome(
            "invalid",
            community,
            error_code="invalid_link",
            error_message="Telegram could not resolve this link.",
        )
    if isinstance(
        error,
        (
            errors.InviteHashExpiredError,
            errors.ChatInvitePermanentError,
            errors.InviteRevokedMissingError,
        ),
    ):
        return _outcome(
            "expired",
            community,
            error_code="invite_expired",
            error_message="This invitation link has expired or was revoked.",
        )
    if isinstance(error, (errors.InviteHashInvalidError, errors.InviteHashEmptyError)):
        return _outcome(
            "invalid",
            community,
            error_code="invite_invalid",
            error_message="This invitation link is not valid.",
        )
    if isinstance(error, errors.ChannelPrivateError):
        return _outcome(
            "invalid",
            community,
            error_code="channel_private",
            error_message="This community is private or no longer available.",
        )
    if isinstance(error, (errors.UserBannedInChannelError, errors.ChatWriteForbiddenError)):
        return _outcome(
            "failed",
            community,
            error_code="banned",
            error_message="This Telegram account is not allowed to join this community.",
        )
    if isinstance(error, (errors.ChannelsTooMuchError, errors.UserChannelsTooMuchError)):
        return _outcome(
            "failed",
            community,
            error_code="channels_limit",
            error_message="This Telegram account has reached its joined-channels limit.",
        )
    if isinstance(error, errors.ChatAdminInviteRequiredError):
        return _outcome(
            "failed",
            community,
            error_code="admin_invite_required",
            error_message="Only administrators can add members to this community.",
        )
    if isinstance(
        error,
        (
            errors.AuthKeyUnregisteredError,
            errors.SessionRevokedError,
            errors.SessionExpiredError,
            errors.AuthKeyInvalidError,
            errors.AuthKeyNotFound,
        ),
    ):
        return _outcome(
            "failed",
            community,
            error_code="session_revoked",
            error_message="Telegram no longer accepts this session. Reconnect your account.",
            fatal_auth=True,
        )
    if isinstance(error, errors.AuthKeyDuplicatedError):
        return _outcome(
            "failed",
            community,
            error_code="session_conflict",
            error_message="This Telegram session was used from another location. Reconnect your account.",
            fatal_auth=True,
        )
    if isinstance(error, (errors.UserDeactivatedError, errors.UserDeactivatedBanError)):
        return _outcome(
            "failed",
            community,
            error_code="account_unavailable",
            error_message="This Telegram account is not available.",
            fatal_auth=True,
        )
    if isinstance(error, (asyncio.TimeoutError, TimeoutError, ConnectionError, OSError)):
        return _outcome(
            "failed",
            community,
            error_code="network_error",
            error_message="Could not reach Telegram. Check your internet connection and retry.",
        )
    if isinstance(error, errors.RPCError):
        return _outcome(
            "failed",
            community,
            error_code="telegram_error",
            error_message="Telegram rejected this request. Check that the community is accessible and try again.",
        )
    return _outcome(
        "failed",
        community,
        error_code="telegram_error",
        error_message="Telegram did not complete this request.",
    )


async def _is_participant(client: Any, entity: Any) -> bool:
    """Return whether the signed-in account is currently a participant."""

    if isinstance(entity, types.Channel):
        try:
            await client(GetParticipantRequest(entity, InputPeerSelf()))
            return True
        except errors.UserNotParticipantError:
            return False
    if isinstance(entity, types.Chat):
        result = await client(GetFullChatRequest(entity.id))
        full_chat = getattr(result, "full_chat", None)
        participants = getattr(
            getattr(full_chat, "participants", None),
            "participants",
            None,
        )
        me = await client.get_me()
        me_id = getattr(me, "id", None)
        if not isinstance(me_id, int) or not isinstance(participants, (list, tuple)):
            return False
        return any(getattr(participant, "user_id", None) == me_id for participant in participants)
    return False


def _extract_chat(result: Any) -> Any:
    """Find the joined Channel/Chat in Telethon Updates-like results."""

    if isinstance(result, (types.Channel, types.Chat)):
        return result
    if result is None:
        return None
    if isinstance(result, (list, tuple)):
        for item in result:
            found = _extract_chat(item)
            if found is not None:
                return found
        return None
    chats = getattr(result, "chats", None)
    if isinstance(chats, (list, tuple)):
        for chat in chats:
            if isinstance(chat, (types.Channel, types.Chat)):
                return chat
    updates = getattr(result, "updates", None)
    if updates is not None and updates is not result:
        return _extract_chat(updates)
    return None


def _inspection(
    status: str,
    community: _Community | None = None,
    *,
    access_requirement: str = "unknown",
    evidence_code: str | None = None,
    evidence_message: str | None = None,
    retry_after_seconds: int | None = None,
    fatal_auth: bool = False,
) -> LinkInspection:
    info = community or _Community()
    return LinkInspection(
        status=status,
        access_requirement=access_requirement,
        community_id=info.id,
        community_username=info.username,
        community_title=info.title,
        evidence_code=evidence_code,
        evidence_message=evidence_message,
        retry_after_seconds=retry_after_seconds,
        fatal_auth=fatal_auth,
    )


def _inspection_from_outcome(
    outcome: JoinOutcome,
    *,
    access_requirement: str = "unknown",
) -> LinkInspection:
    status_map = {
        "joined": "already_member",
        "already_joined": "already_member",
        "approval_required": "active",
        "invalid": "invalid",
        "expired": "expired",
        "rate_limited": "rate_limited",
    }
    status = status_map.get(outcome.status, "failed")
    return _inspection(
        status,
        _Community(
            id=outcome.community_id,
            username=outcome.community_username,
            title=outcome.community_title,
        ),
        access_requirement=access_requirement,
        evidence_code=outcome.error_code,
        evidence_message=outcome.error_message,
        retry_after_seconds=outcome.retry_after_seconds,
        fatal_auth=outcome.fatal_auth,
    )


async def inspect_public_link(client: Any, username: str) -> LinkInspection:
    """Inspect a public username without joining or sending a join request."""

    if not isinstance(username, str) or not username.strip():
        return _inspection(
            "invalid",
            evidence_code="username_invalid",
            evidence_message="This public username is not valid.",
        )
    cleaned_username = username.strip().lstrip("@").lower()
    try:
        entity = await client.get_entity(cleaned_username)
    except ValueError:
        return _inspection(
            "invalid",
            evidence_code="username_not_found",
            evidence_message="This public username could not be found on Telegram.",
        )
    except Exception as error:
        return _inspection_from_outcome(map_exception(error))

    if not isinstance(entity, (types.Channel, types.Chat)):
        return _inspection(
            "invalid",
            evidence_code="not_group_or_channel",
            evidence_message="This username does not point to a Telegram group or channel.",
        )

    community = _community_from_entity(entity)
    approval_required = bool(getattr(entity, "join_request", False))
    access = "approval_required" if approval_required else "direct"
    try:
        member = await _is_participant(client, entity)
    except Exception as error:
        return _inspection_from_outcome(map_exception(error, community), access_requirement=access)
    if member:
        return _inspection(
            "already_member",
            community,
            access_requirement=access,
            evidence_code="already_member",
            evidence_message="This Telegram account is already a member.",
        )
    if isinstance(entity, types.Chat):
        return _inspection(
            "failed",
            community,
            access_requirement=access,
            evidence_code="unsupported_chat",
            evidence_message="Basic groups cannot be joined from a public username.",
        )
    if approval_required:
        return _inspection(
            "active",
            community,
            access_requirement="approval_required",
            evidence_code="approval_required",
            evidence_message="An administrator must approve join requests for this community.",
        )
    return _inspection(
        "active",
        community,
        access_requirement="direct",
        evidence_code="active",
        evidence_message=None,
    )


async def inspect_private_invite(client: Any, invite_url: str) -> LinkInspection:
    """Inspect a private invitation without importing or joining it."""

    try:
        parsed = parse_link(invite_url)
    except LinkParseError:
        return _inspection(
            "invalid",
            evidence_code="invite_invalid",
            evidence_message="This private invitation link is not valid.",
        )
    invite_hash = parsed.invite_hash
    if parsed.kind != "private_invite" or not invite_hash:
        return _inspection(
            "invalid",
            evidence_code="invite_invalid",
            evidence_message="This private invitation link is not valid.",
        )

    try:
        invite = await client(CheckChatInviteRequest(invite_hash))
    except Exception as error:
        return _inspection_from_outcome(map_exception(error))

    if isinstance(invite, types.ChatInviteAlready):
        chat = getattr(invite, "chat", None)
        return _inspection(
            "already_member",
            _community_from_entity(chat),
            access_requirement="direct",
            evidence_code="already_member",
            evidence_message="This Telegram account is already a member.",
        )
    if isinstance(invite, types.ChatInvite):
        community = _Community(title=_clean_text(getattr(invite, "title", None), 255))
        if bool(getattr(invite, "request_needed", False)):
            return _inspection(
                "active",
                community,
                access_requirement="approval_required",
                evidence_code="approval_required",
                evidence_message="An administrator must approve join requests for this community.",
            )
        return _inspection(
            "active",
            community,
            access_requirement="direct",
            evidence_code="active",
            evidence_message=None,
        )
    if isinstance(invite, types.ChatInvitePeek):
        return _inspection(
            "active",
            _community_from_entity(getattr(invite, "chat", None)),
            access_requirement="direct",
            evidence_code="active",
            evidence_message=None,
        )
    return _inspection(
        "failed",
        evidence_code="telegram_error",
        evidence_message="Telegram returned an unexpected invitation response.",
    )


async def join_public_link(
    client: Any,
    username: str,
    *,
    now: datetime | None = None,
) -> JoinOutcome:
    """Resolve a public username, verify peer type, then join if needed."""

    del now  # Retry timing is computed when the queue persists rate limits.
    if not isinstance(username, str) or not username.strip():
        return _outcome(
            "invalid",
            error_code="username_invalid",
            error_message="This public username is not valid.",
        )
    cleaned_username = username.strip().lstrip("@").lower()
    try:
        entity = await client.get_entity(cleaned_username)
    except ValueError:
        return _outcome(
            "invalid",
            error_code="username_not_found",
            error_message="This public username could not be found on Telegram.",
        )
    except Exception as error:  # Telethon maps network/RPC failures here
        return map_exception(error)

    if not isinstance(entity, (types.Channel, types.Chat)):
        return _outcome(
            "invalid",
            error_code="not_group_or_channel",
            error_message="This username does not point to a Telegram group or channel.",
        )

    community = _community_from_entity(entity)
    try:
        if await _is_participant(client, entity):
            return _outcome("already_joined", community)
    except Exception as error:
        return map_exception(error, community)

    if isinstance(entity, types.Chat):
        return _outcome(
            "failed",
            community,
            error_code="unsupported_chat",
            error_message="Basic groups cannot be joined from a public username.",
        )

    try:
        result = await client(JoinChannelRequest(entity))
    except Exception as error:
        return map_exception(error, community)

    if type(result).__name__ == "ChatInviteJoinResultWebView":
        return _outcome(
            "approval_required",
            community,
            error_code="webview_required",
            error_message="Telegram requires opening a confirmation page before this account can join.",
        )

    try:
        verified = await _is_participant(client, entity)
    except Exception as error:
        mapped = map_exception(error, community)
        if mapped.status == "rate_limited" or mapped.fatal_auth:
            return mapped
        return _outcome(
            "failed",
            community,
            error_code="membership_unconfirmed",
            error_message="Telegram accepted the request, but membership could not be confirmed.",
        )
    if verified:
        return _outcome("joined", community)
    return _outcome(
        "failed",
        community,
        error_code="membership_unconfirmed",
        error_message="Telegram accepted the request, but membership could not be confirmed yet. Retry to verify.",
    )


async def join_private_invite(
    client: Any,
    invite_url: str,
    *,
    now: datetime | None = None,
) -> JoinOutcome:
    """Inspect a private invite, send the join request, and verify membership."""

    del now  # Retry timing is computed when the queue persists rate limits.
    try:
        parsed = parse_link(invite_url)
    except LinkParseError:
        return _outcome(
            "invalid",
            error_code="invite_invalid",
            error_message="This private invitation link is not valid.",
        )
    invite_hash = parsed.invite_hash
    if parsed.kind != "private_invite" or not invite_hash:
        return _outcome(
            "invalid",
            error_code="invite_invalid",
            error_message="This private invitation link is not valid.",
        )

    try:
        invite = await client(CheckChatInviteRequest(invite_hash))
    except Exception as error:
        return map_exception(error)

    request_needed = False
    if isinstance(invite, types.ChatInviteAlready):
        chat = getattr(invite, "chat", None)
        return _outcome("already_joined", _community_from_entity(chat))
    if isinstance(invite, types.ChatInvite):
        community = _Community(title=_clean_text(getattr(invite, "title", None), 255))
        request_needed = bool(getattr(invite, "request_needed", False))
    elif isinstance(invite, types.ChatInvitePeek):
        community = _community_from_entity(getattr(invite, "chat", None))
    else:
        return _outcome(
            "failed",
            error_code="telegram_error",
            error_message="Telegram returned an unexpected invitation response.",
        )

    try:
        result = await client(ImportChatInviteRequest(invite_hash))
    except errors.InviteRequestSentError:
        return _outcome(
            "approval_required",
            community,
            error_code="approval_required",
            error_message="Join request sent. An administrator must approve it.",
        )
    except Exception as error:
        return map_exception(error, community)

    if type(result).__name__ == "ChatInviteJoinResultWebView":
        return _outcome(
            "approval_required",
            community,
            error_code="webview_required",
            error_message="Telegram requires opening a confirmation page before this account can join.",
        )

    chat = _extract_chat(result)
    if chat is not None:
        community = _merge(community, _community_from_entity(chat))

    if request_needed:
        verified = False
        if isinstance(chat, (types.Channel, types.Chat)):
            try:
                verified = await _is_participant(client, chat)
            except Exception:
                verified = False
        if verified:
            return _outcome("joined", community)
        return _outcome(
            "approval_required",
            community,
            error_code="approval_required",
            error_message="Join request sent. An administrator must approve it.",
        )

    if isinstance(chat, (types.Channel, types.Chat)):
        try:
            verified = await _is_participant(client, chat)
        except Exception as error:
            mapped = map_exception(error, community)
            if mapped.status == "rate_limited" or mapped.fatal_auth:
                return mapped
            return _outcome(
                "failed",
                community,
                error_code="membership_unconfirmed",
                error_message="Telegram accepted the request, but membership could not be confirmed.",
            )
        if verified:
            return _outcome("joined", community)
        return _outcome(
            "failed",
            community,
            error_code="membership_unconfirmed",
            error_message="Telegram accepted the request, but membership could not be confirmed yet. Retry to verify.",
        )

    # A successful ImportChatInviteRequest is Telegram's confirmation when the
    # response does not carry a chat entity to verify separately.
    return _outcome("joined", community)
