"""Tests for the Telethon join engine and sequential queue worker.

No network connection is made. A protocol-shaped fake Telethon client replaces
the real client, and a mutable clock drives rate-limit scheduling. Tests that
use the encrypted session stores need Windows DPAPI.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import sqlite3
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient
from telethon import errors, types
from telethon.tl.functions.channels import GetParticipantRequest, JoinChannelRequest
from telethon.tl.functions.messages import (
    CheckChatInviteRequest,
    GetFullChatRequest,
    ImportChatInviteRequest,
)

from app.config import Settings
from app.database import create_database_engine, create_session_factory
from app.main import create_app
from app.services.migration_service import run_migrations
from app.services.queue_service import QueueError, QueueService
from app.services.security_service import TOKEN_HEADER_NAME
from app.services.session_crypto import ProtectedKeyStore
from app.services.telegram_auth_service import TelegramAuthService
from app.services.telegram_storage import CredentialsStore, SessionStore
from app.telegram.join_engine import (
    FATAL_AUTH_CODES,
    JoinOutcome,
    join_private_invite,
    join_public_link,
    map_exception,
)
from app.workers.queue_worker import QueueWorker

pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Worker integration tests use Windows DPAPI-protected session storage",
)

PUBLIC_URL = "https://t.me/alpha_group"
PUBLIC_URL_2 = "https://t.me/beta_group"
INVITE_SECRET = "WkSeCrEt123456"
INVITE_URL = f"https://t.me/+{INVITE_SECRET}"
API_ID = 123456
API_HASH = "0123456789abcdef0123456789abcdef"
FAKE_SESSION_STRING = "FAKE-SESSION-STRING-0123456789abcdef0123456789abcdef"
_DEFAULT = object()


class ChatInviteJoinResultWebView:
    """Stand-in for Telethon's WebView join response class name."""


def make_channel(
    channel_id: int,
    username: str | None,
    title: str,
    *,
    megagroup: bool = True,
) -> types.Channel:
    return types.Channel(
        id=channel_id,
        title=title,
        photo=types.ChatPhotoEmpty(),
        date=None,
        username=username,
        megagroup=megagroup,
        access_hash=1000 + channel_id,
    )


def make_basic_chat(chat_id: int, title: str) -> types.Chat:
    return types.Chat(
        id=chat_id,
        title=title,
        photo=types.ChatPhotoEmpty(),
        participants_count=3,
        date=None,
        version=1,
    )


def make_invite(
    title: str,
    *,
    request_needed: bool = False,
    megagroup: bool = True,
) -> types.ChatInvite:
    return types.ChatInvite(
        title=title,
        photo=types.ChatPhotoEmpty(),
        participants_count=10,
        color=0,
        channel=True,
        megagroup=megagroup,
        request_needed=request_needed,
    )


class FakeWorld:
    """Shared mutable Telegram state for protocol-shaped fake clients."""

    def __init__(self) -> None:
        self.me_id = 777
        self.entities: dict[str, Any] = {}
        self.entity_errors: dict[str, BaseException] = {}
        self.members: set[tuple[str, int]] = set()
        self.participant_errors: dict[int, BaseException] = {}
        self.join_errors: dict[int | str, BaseException] = {}
        self.join_webview_ids: set[int] = set()
        self.confirm_joins = True
        self.invite_checks: dict[str, Any] = {}
        self.invite_imports: dict[str, Any] = {}
        self.connect_error: BaseException | None = None
        self.on_request: Callable[..., Any] | None = None
        self.clients: list[FakeClient] = []
        self.calls: list[str] = []

    def factory(self, session_string: str, api_id: int, api_hash: str) -> FakeClient:
        return FakeClient(self, session_string, api_id, api_hash)

    async def resolve_handler(self, handler: Any, *args: Any) -> Any:
        if isinstance(handler, BaseException):
            raise handler
        if callable(handler):
            handler = handler(*args)
        if inspect.isawaitable(handler):
            handler = await handler
        if isinstance(handler, BaseException):
            raise handler
        return handler


class FakeClient:
    """Minimal Telethon client surface used by join_engine and auth service."""

    def __init__(
        self,
        world: FakeWorld,
        session_string: str,
        api_id: int,
        api_hash: str,
    ) -> None:
        self.world = world
        self.session_string = session_string
        self.api_id = api_id
        self.api_hash = api_hash
        self.connected = False
        self.disconnected = False
        self.disconnect_calls = 0
        self.session = SimpleNamespace(save=lambda: FAKE_SESSION_STRING)
        world.clients.append(self)

    async def connect(self) -> None:
        self.world.calls.append("connect")
        if self.world.connect_error is not None:
            raise self.world.connect_error
        self.connected = True

    async def disconnect(self) -> None:
        self.world.calls.append("disconnect")
        self.connected = False
        self.disconnected = True
        self.disconnect_calls += 1

    async def get_me(self) -> Any:
        self.world.calls.append("get_me")
        return SimpleNamespace(id=self.world.me_id, username="alice")

    async def get_entity(self, peer: str) -> Any:
        cleaned = str(peer).lstrip("@").lower()
        self.world.calls.append(f"get_entity:{cleaned}")
        if self.world.on_request is not None:
            result = self.world.on_request(self, SimpleNamespace(kind="get_entity", peer=cleaned))
            if inspect.isawaitable(result):
                result = await result
            if result is not _DEFAULT:
                return result
        error = self.world.entity_errors.get(cleaned)
        if error is not None:
            raise error
        if cleaned in self.world.entities:
            return self.world.entities[cleaned]
        raise ValueError("unknown username")

    async def __call__(self, request: Any) -> Any:
        name = type(request).__name__
        detail = ""
        if isinstance(request, JoinChannelRequest):
            detail = f":{request.channel.id}"
        elif isinstance(request, GetParticipantRequest):
            detail = f":{request.channel.id}"
        elif isinstance(request, GetFullChatRequest):
            detail = f":{request.chat_id}"
        self.world.calls.append(name + detail)
        if self.world.on_request is not None:
            result = self.world.on_request(self, request)
            if inspect.isawaitable(result):
                result = await result
            if result is not _DEFAULT:
                return result
        return await self._handle(request)

    async def _handle(self, request: Any) -> Any:
        world = self.world
        if isinstance(request, GetParticipantRequest):
            channel_id = int(request.channel.id)
            error = world.participant_errors.get(channel_id)
            if error is not None:
                raise error
            if ("channel", channel_id) in world.members:
                return SimpleNamespace(participant=SimpleNamespace(user_id=world.me_id))
            raise errors.UserNotParticipantError(request=None)

        if isinstance(request, GetFullChatRequest):
            chat_id = int(request.chat_id)
            participants = (
                [SimpleNamespace(user_id=world.me_id)]
                if ("chat", chat_id) in world.members
                else []
            )
            return SimpleNamespace(
                full_chat=SimpleNamespace(
                    participants=SimpleNamespace(participants=participants)
                )
            )

        if isinstance(request, JoinChannelRequest):
            channel = request.channel
            error = world.join_errors.get(channel.id)
            if error is None:
                error = world.join_errors.get(getattr(channel, "username", None) or "")
            if error is not None:
                raise error
            if channel.id in world.join_webview_ids:
                return ChatInviteJoinResultWebView()
            if world.confirm_joins:
                world.members.add(("channel", int(channel.id)))
            return SimpleNamespace(chats=[channel], updates=[])

        if isinstance(request, CheckChatInviteRequest):
            if request.hash not in world.invite_checks:
                raise errors.InviteHashInvalidError(request=None)
            return await world.resolve_handler(world.invite_checks[request.hash], self, request)

        if isinstance(request, ImportChatInviteRequest):
            if request.hash not in world.invite_imports:
                return SimpleNamespace(chats=[], updates=[])
            return await world.resolve_handler(world.invite_imports[request.hash], self, request)

        raise AssertionError(f"Unexpected request type: {type(request).__name__}")


class MutableClock:
    def __init__(self) -> None:
        self.current = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.current

    def advance(self, seconds: int) -> None:
        self.current = self.current + timedelta(seconds=seconds)


def db_execute(settings: Settings, sql: str, params: tuple[Any, ...] = ()) -> None:
    connection = sqlite3.connect(str(settings.database_path), timeout=5)
    try:
        connection.execute(sql, params)
        connection.commit()
    finally:
        connection.close()


def db_query(
    settings: Settings,
    sql: str,
    params: tuple[Any, ...] = (),
) -> list[tuple[Any, ...]]:
    connection = sqlite3.connect(str(settings.database_path), timeout=5)
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()


def seed_connected_account(settings: Settings) -> None:
    settings.ensure_directories()
    key_store = ProtectedKeyStore(settings.session_key_path)
    key_store.get_or_create()
    SessionStore(settings.telegram_session_path, key_store).save(FAKE_SESSION_STRING)
    CredentialsStore(settings.telegram_credentials_path, key_store).save(API_ID, API_HASH)
    db_execute(
        settings,
        (
            "INSERT OR REPLACE INTO telegram_account "
            "(id, telegram_user_id, username, display_name, phone_masked, session_file, "
            "is_authorized, account_kind, connection_status, connected_at, "
            "last_verified_at, created_at, updated_at) "
            "VALUES (1, 987654321, 'alice', 'Alice Example', '+14***23', "
            "'telegram.session.enc', 1, 'telegram', 'connected', "
            "'2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00', "
            "'2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')"
        ),
    )


@asynccontextmanager
async def worker_stack(
    settings: Settings,
    world: FakeWorld,
    clock: MutableClock,
    *,
    wait_cap: float = 0.02,
    recover: bool = True,
    start_worker: bool = True,
):
    settings.ensure_directories()
    run_migrations(settings.database_path, settings.backups_dir, keep_backups=settings.backup_keep)
    seed_connected_account(settings)
    engine = create_database_engine(settings.database_path)
    session_factory = create_session_factory(engine)
    auth = TelegramAuthService(settings, session_factory, client_factory=world.factory)
    service = QueueService(settings, session_factory)
    if recover:
        await service.recover_interrupted()
    worker = QueueWorker(
        service,
        auth,
        now=clock,
        wait_cap_seconds=wait_cap,
        shutdown_timeout=2.0,
    )
    if start_worker:
        worker.start()
    context = SimpleNamespace(
        settings=settings,
        world=world,
        clock=clock,
        engine=engine,
        session_factory=session_factory,
        auth=auth,
        service=service,
        worker=worker,
    )
    try:
        yield context
    finally:
        await worker.shutdown()
        await service.shutdown()
        await auth.shutdown()
        await engine.dispose()


async def wait_until(
    predicate: Callable[[], Any],
    *,
    timeout: float = 5.0,
    message: str = "condition",
) -> Any:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        result = predicate()
        if inspect.isawaitable(result):
            result = await result
        if result:
            return result
        if loop.time() >= deadline:
            raise AssertionError(f"Timed out waiting for {message}")
        await asyncio.sleep(0.01)


async def wait_for_state(
    service: QueueService,
    predicate: Callable[[Any], bool],
    *,
    timeout: float = 5.0,
    message: str = "queue state",
):
    async def check():
        state = await service.get_state()
        return state if predicate(state) else None

    return await wait_until(check, timeout=timeout, message=message)


def items_by_username(state: Any) -> dict[str | None, Any]:
    return {item.public_username: item for item in state.items}


async def history_types(service: QueueService) -> list[str]:
    page = await service.list_history(limit=200)
    return [event.event_type for event in reversed(page.events)]


# ---------------------------------------------------------------- join_engine


def test_map_exception_maps_known_telethon_categories() -> None:
    flood = map_exception(errors.FloodWaitError(request=None, capture=12))
    assert flood.status == "rate_limited"
    assert flood.error_code == "flood_wait"
    assert flood.retry_after_seconds == 12

    assert map_exception(errors.UserAlreadyParticipantError(request=None)).status == "already_joined"

    approval = map_exception(errors.InviteRequestSentError(request=None))
    assert approval.status == "approval_required"
    assert approval.error_code == "approval_required"

    expired = map_exception(errors.InviteHashExpiredError(request=None))
    assert expired.status == "expired"
    assert expired.error_code == "invite_expired"

    invalid = map_exception(errors.InviteHashInvalidError(request=None))
    assert invalid.status == "invalid"
    assert invalid.error_code == "invite_invalid"

    # AuthKeyNotFound is a plain class in Telethon and must not be mistaken
    # for a nonexistent attribute.
    for error, code in [
        (errors.AuthKeyUnregisteredError(request=None), "session_revoked"),
        (errors.SessionRevokedError(request=None), "session_revoked"),
        (errors.SessionExpiredError(request=None), "session_revoked"),
        (errors.AuthKeyInvalidError(request=None), "session_revoked"),
        (errors.AuthKeyNotFound(), "session_revoked"),
    ]:
        mapped = map_exception(error)
        assert mapped.status == "failed"
        assert mapped.error_code == code
        assert mapped.fatal_auth is True
        assert mapped.error_code in FATAL_AUTH_CODES

    conflict = map_exception(errors.AuthKeyDuplicatedError(request=None))
    assert conflict.error_code == "session_conflict"
    assert conflict.fatal_auth is True

    unavailable = map_exception(errors.UserDeactivatedBanError(request=None))
    assert unavailable.error_code == "account_unavailable"
    assert unavailable.fatal_auth is True

    network = map_exception(TimeoutError("timed out"))
    assert network.status == "failed"
    assert network.error_code == "network_error"
    assert network.fatal_auth is False
    assert map_exception(OSError("socket")).error_code == "network_error"

    rpc = map_exception(errors.RPCError(None, "SECRET RAW RPC MESSAGE"))
    assert rpc.status == "failed"
    assert rpc.error_code == "telegram_error"
    assert "SECRET RAW" not in (rpc.error_message or "")

    unknown = map_exception(RuntimeError("unexpected SECRET VALUE"))
    assert unknown.status == "failed"
    assert unknown.error_code == "telegram_error"
    assert "SECRET" not in (unknown.error_message or "")


async def test_public_join_resolves_entity_and_verifies_membership() -> None:
    world = FakeWorld()
    alpha = make_channel(111, "alpha_group", "Alpha")
    world.entities["alpha_group"] = alpha
    client = world.factory(FAKE_SESSION_STRING, API_ID, API_HASH)
    await client.connect()

    outcome = await join_public_link(client, "@Alpha_Group")

    assert outcome == JoinOutcome(
        status="joined",
        community_id=111,
        community_username="alpha_group",
        community_title="Alpha",
    )
    assert world.members == {("channel", 111)}
    assert world.calls.count("JoinChannelRequest:111") == 1
    assert world.calls.count("GetParticipantRequest:111") == 2


async def test_public_join_already_member_does_not_join_again() -> None:
    world = FakeWorld()
    world.entities["alpha_group"] = make_channel(111, "alpha_group", "Alpha")
    world.members.add(("channel", 111))
    client = world.factory(FAKE_SESSION_STRING, API_ID, API_HASH)

    outcome = await join_public_link(client, "alpha_group")

    assert outcome.status == "already_joined"
    assert outcome.community_id == 111
    assert "JoinChannelRequest:111" not in world.calls


async def test_public_join_rejects_non_communities_and_basic_chats() -> None:
    world = FakeWorld()
    world.entities["alice_user"] = SimpleNamespace(id=5, username="alice_user", title="Alice")
    world.entities["chat_group"] = make_basic_chat(9, "Basic Chat")
    client = world.factory(FAKE_SESSION_STRING, API_ID, API_HASH)

    user_outcome = await join_public_link(client, "alice_user")
    assert user_outcome.status == "invalid"
    assert user_outcome.error_code == "not_group_or_channel"

    missing = await join_public_link(client, "does_not_exist")
    assert missing.status == "invalid"
    assert missing.error_code == "username_not_found"

    world.entity_errors["bad_name"] = errors.UsernameInvalidError(request=None)
    invalid = await join_public_link(client, "bad_name")
    assert invalid.status == "invalid"
    assert invalid.error_code == "username_not_found"

    basic_not_member = await join_public_link(client, "chat_group")
    assert basic_not_member.status == "failed"
    assert basic_not_member.error_code == "unsupported_chat"
    assert basic_not_member.community_id == 9
    assert "GetFullChatRequest:9" in world.calls
    assert "JoinChannelRequest:9" not in world.calls

    world.members.add(("chat", 9))
    basic_member = await join_public_link(client, "chat_group")
    assert basic_member.status == "already_joined"
    assert basic_member.community_id == 9


async def test_public_join_requires_membership_confirmation_before_joined() -> None:
    world = FakeWorld()
    world.entities["alpha_group"] = make_channel(111, "alpha_group", "Alpha")
    world.confirm_joins = False
    client = world.factory(FAKE_SESSION_STRING, API_ID, API_HASH)

    unconfirmed = await join_public_link(client, "alpha_group")
    assert unconfirmed.status == "failed"
    assert unconfirmed.error_code == "membership_unconfirmed"

    # Retry sees the now-confirmed membership before making another join call.
    world.confirm_joins = True
    world.members.add(("channel", 111))
    joins_before = world.calls.count("JoinChannelRequest:111")
    retry = await join_public_link(client, "alpha_group")
    assert retry.status == "already_joined"
    assert retry.community_id == 111
    assert world.calls.count("JoinChannelRequest:111") == joins_before


async def test_public_join_maps_join_errors_and_webview() -> None:
    world = FakeWorld()
    world.entities["alpha_group"] = make_channel(111, "alpha_group", "Alpha")
    world.entities["flood_group"] = make_channel(112, "flood_group", "Flood")
    world.entities["web_group"] = make_channel(113, "web_group", "Web")
    world.join_errors[111] = errors.FloodWaitError(request=None, capture=77)
    world.join_webview_ids.add(113)
    client = world.factory(FAKE_SESSION_STRING, API_ID, API_HASH)

    limited = await join_public_link(client, "alpha_group")
    assert limited.status == "rate_limited"
    assert limited.retry_after_seconds == 77
    assert limited.community_id == 111

    webview = await join_public_link(client, "web_group")
    assert webview.status == "approval_required"
    assert webview.error_code == "webview_required"
    assert webview.community_id == 113

    world.join_errors[112] = errors.ChannelPrivateError(request=None)
    private = await join_public_link(client, "flood_group")
    assert private.status == "invalid"
    assert private.error_code == "channel_private"

    world.entities["revoked_group"] = make_channel(114, "revoked_group", "Revoked")
    world.join_errors[114] = errors.AuthKeyInvalidError(request=None)
    revoked = await join_public_link(client, "revoked_group")
    assert revoked.status == "failed"
    assert revoked.error_code == "session_revoked"
    assert revoked.fatal_auth is True

    world.entity_errors["boom_group"] = errors.RPCError(None, "SECRET RPC")
    rpc = await join_public_link(client, "boom_group")
    assert rpc.status == "failed"
    assert rpc.error_code == "telegram_error"
    assert "SECRET" not in (rpc.error_message or "")

    world.entity_errors["slow_group"] = TimeoutError("SECRET TIMEOUT")
    timeout = await join_public_link(client, "slow_group")
    assert timeout.status == "failed"
    assert timeout.error_code == "network_error"
    assert "SECRET" not in (timeout.error_message or "")


async def test_private_invite_inspection_outcomes() -> None:
    world = FakeWorld()
    channel = make_channel(333, "secret_group", "Secret Group")
    client = world.factory(FAKE_SESSION_STRING, API_ID, API_HASH)

    world.invite_checks[INVITE_SECRET] = types.ChatInviteAlready(chat=channel)
    already = await join_private_invite(client, INVITE_URL)
    assert already.status == "already_joined"
    assert already.community_id == 333
    assert already.community_username == "secret_group"
    assert already.community_title == "Secret Group"
    assert "ImportChatInviteRequest" not in world.calls

    world.invite_checks[INVITE_SECRET] = errors.InviteHashInvalidError(request=None)
    invalid = await join_private_invite(client, INVITE_URL)
    assert invalid.status == "invalid"
    assert invalid.error_code == "invite_invalid"
    assert INVITE_SECRET not in (invalid.error_message or "")

    world.invite_checks[INVITE_SECRET] = errors.InviteHashExpiredError(request=None)
    expired = await join_private_invite(client, INVITE_URL)
    assert expired.status == "expired"
    assert expired.error_code == "invite_expired"

    public_url = await join_private_invite(client, PUBLIC_URL)
    assert public_url.status == "invalid"
    assert public_url.error_code == "invite_invalid"

    malformed = await join_private_invite(client, "not a link")
    assert malformed.status == "invalid"
    assert malformed.error_code == "invite_invalid"


async def test_private_invite_join_verifies_membership() -> None:
    world = FakeWorld()
    channel = make_channel(333, "secret_group", "Secret Group")
    client = world.factory(FAKE_SESSION_STRING, API_ID, API_HASH)
    world.invite_checks[INVITE_SECRET] = make_invite("Invite Title")
    import_calls = {"count": 0}

    def import_ok(_client: FakeClient, _request: ImportChatInviteRequest) -> Any:
        import_calls["count"] += 1
        if import_calls["count"] == 1:
            world.members.add(("channel", 333))
        return SimpleNamespace(chats=[channel], updates=[])

    world.invite_imports[INVITE_SECRET] = import_ok
    joined = await join_private_invite(client, INVITE_URL)
    assert joined.status == "joined"
    assert joined.community_id == 333
    assert joined.community_username == "secret_group"
    assert joined.community_title == "Secret Group"

    # Import accepted but membership check not yet visible -> uncertain failure.
    world.members.discard(("channel", 333))
    unconfirmed = await join_private_invite(client, INVITE_URL)
    assert unconfirmed.status == "failed"
    assert unconfirmed.error_code == "membership_unconfirmed"

    # Telegram now reports the account as already a member on retry.
    world.invite_checks[INVITE_SECRET] = types.ChatInviteAlready(chat=channel)
    retry = await join_private_invite(client, INVITE_URL)
    assert retry.status == "already_joined"
    assert retry.community_id == 333


async def test_private_invite_peek_approval_and_webview_paths() -> None:
    world = FakeWorld()
    channel = make_channel(333, "secret_group", "Secret Group")
    client = world.factory(FAKE_SESSION_STRING, API_ID, API_HASH)

    world.invite_checks[INVITE_SECRET] = types.ChatInvitePeek(
        chat=channel,
        expires=datetime.now(timezone.utc),
    )

    def import_ok(_client: FakeClient, _request: ImportChatInviteRequest) -> Any:
        world.members.add(("channel", 333))
        return SimpleNamespace(chats=[channel], updates=[])

    world.invite_imports[INVITE_SECRET] = import_ok
    peek = await join_private_invite(client, INVITE_URL)
    assert peek.status == "joined"
    assert peek.community_id == 333

    world.invite_checks[INVITE_SECRET] = make_invite("Request Needed", request_needed=True)
    world.invite_imports[INVITE_SECRET] = lambda *_args: SimpleNamespace(chats=[], updates=[])
    approval = await join_private_invite(client, INVITE_URL)
    assert approval.status == "approval_required"
    assert approval.error_code == "approval_required"

    world.invite_imports[INVITE_SECRET] = errors.InviteRequestSentError(request=None)
    sent = await join_private_invite(client, INVITE_URL)
    assert sent.status == "approval_required"
    assert sent.error_code == "approval_required"

    world.invite_imports[INVITE_SECRET] = lambda *_args: ChatInviteJoinResultWebView()
    webview = await join_private_invite(client, INVITE_URL)
    assert webview.status == "approval_required"
    assert webview.error_code == "webview_required"

    world.invite_imports[INVITE_SECRET] = errors.FloodWaitError(request=None, capture=15)
    limited = await join_private_invite(client, INVITE_URL)
    assert limited.status == "rate_limited"
    assert limited.retry_after_seconds == 15


# --------------------------------------------------------- queue worker tests


async def test_worker_does_not_start_without_confirmation(make_settings) -> None:
    settings: Settings = make_settings()
    world = FakeWorld()
    world.entities["alpha_group"] = make_channel(111, "alpha_group", "Alpha")
    clock = MutableClock()
    async with worker_stack(settings, world, clock) as ctx:
        await ctx.service.add_links(PUBLIC_URL)

        with pytest.raises(QueueError) as raised:
            await ctx.service.start(telegram_connected=True, confirmed=False)
        assert raised.value.code == "confirmation_required"
        await asyncio.sleep(0.05)
        state = await ctx.service.get_state()
        assert state.queue.status == "idle"
        assert state.items[0].status == "pending"
        assert world.clients == []

        await ctx.service.start(telegram_connected=True, confirmed=True)
        ctx.worker.notify()
        state = await wait_for_state(
            ctx.service,
            lambda value: value.queue.status == "completed",
            message="queue completion",
        )
        item = state.items[0]
        assert item.status == "joined"
        assert item.attempt_count == 1
        assert len(world.clients) == 1
        await wait_until(
            lambda: world.clients[0].disconnected,
            message="client disconnect after completion",
        )


async def test_pause_finishes_inflight_call_before_processing_next_item(make_settings) -> None:
    settings: Settings = make_settings()
    world = FakeWorld()
    alpha = make_channel(111, "alpha_group", "Alpha")
    beta = make_channel(222, "beta_group", "Beta")
    world.entities["alpha_group"] = alpha
    world.entities["beta_group"] = beta

    started = asyncio.Event()
    release = asyncio.Event()

    async def gated_join(client: FakeClient, request: Any) -> Any:
        if isinstance(request, JoinChannelRequest) and request.channel.id == 111:
            started.set()
            await release.wait()
            world.members.add(("channel", 111))
            return SimpleNamespace(chats=[alpha], updates=[])
        return _DEFAULT

    world.on_request = gated_join
    clock = MutableClock()
    async with worker_stack(settings, world, clock) as ctx:
        await ctx.service.add_links(f"{PUBLIC_URL}\n{PUBLIC_URL_2}")
        await ctx.service.start(telegram_connected=True, confirmed=True)
        ctx.worker.notify()
        await asyncio.wait_for(started.wait(), timeout=5)

        in_flight = await ctx.service.get_state()
        assert in_flight.items[0].status == "processing"
        assert in_flight.items[1].status == "pending"

        paused = await ctx.service.pause()
        assert paused.queue.status == "paused"
        assert (await ctx.service.get_state()).items[0].status == "processing"
        assert world.clients[0].disconnected is False

        release.set()
        state = await wait_for_state(
            ctx.service,
            lambda value: value.items[0].status == "joined",
            message="in-flight item result",
        )
        assert state.queue.status == "paused"
        assert state.items[1].status == "pending"
        await asyncio.sleep(0.08)
        state = await ctx.service.get_state()
        assert state.queue.status == "paused"
        assert state.items[1].status == "pending"
        assert world.clients[0].disconnected is True
        assert "get_entity:beta_group" not in world.calls

        events = await history_types(ctx.service)
        assert events.index("queue_paused") < events.index("item_joined")
        assert "queue_completed" not in events

        await ctx.service.resume(telegram_connected=True)
        ctx.worker.notify()
        state = await wait_for_state(
            ctx.service,
            lambda value: value.queue.status == "completed",
            message="queue completion after resume",
        )
        assert [item.status for item in state.items] == ["joined", "joined"]
        assert len(world.clients) == 2
        await wait_until(
            lambda: all(client.disconnected for client in world.clients),
            message="all clients disconnected",
        )
        assert all(client.disconnected for client in world.clients)


async def test_stop_finishes_inflight_call_and_keeps_remaining_pending(make_settings) -> None:
    settings: Settings = make_settings()
    world = FakeWorld()
    alpha = make_channel(111, "alpha_group", "Alpha")
    beta = make_channel(222, "beta_group", "Beta")
    world.entities["alpha_group"] = alpha
    world.entities["beta_group"] = beta

    started = asyncio.Event()
    release = asyncio.Event()

    async def gated_join(client: FakeClient, request: Any) -> Any:
        if isinstance(request, JoinChannelRequest) and request.channel.id == 111:
            started.set()
            await release.wait()
            world.members.add(("channel", 111))
            return SimpleNamespace(chats=[alpha], updates=[])
        return _DEFAULT

    world.on_request = gated_join
    clock = MutableClock()
    async with worker_stack(settings, world, clock) as ctx:
        await ctx.service.add_links(f"{PUBLIC_URL}\n{PUBLIC_URL_2}")
        await ctx.service.start(telegram_connected=True, confirmed=True)
        ctx.worker.notify()
        await asyncio.wait_for(started.wait(), timeout=5)

        stopped = await ctx.service.stop()
        assert stopped.queue.status == "stopped"
        assert (await ctx.service.get_state()).items[0].status == "processing"

        release.set()
        state = await wait_for_state(
            ctx.service,
            lambda value: value.items[0].status == "joined",
            message="in-flight item result",
        )
        assert state.queue.status == "stopped"
        state = await ctx.service.get_state()
        assert state.items[1].status == "pending"
        await asyncio.sleep(0.08)
        state = await ctx.service.get_state()
        assert state.queue.status == "stopped"
        assert state.items[1].status == "pending"
        assert "get_entity:beta_group" not in world.calls
        assert world.clients[0].disconnected is True

        await ctx.service.start(telegram_connected=True, confirmed=True)
        ctx.worker.notify()
        state = await wait_for_state(
            ctx.service,
            lambda value: value.queue.status == "completed",
            message="queue completion after restart",
        )
        assert [item.status for item in state.items] == ["joined", "joined"]


async def test_rate_limit_waits_until_due_and_holds_later_items(make_settings) -> None:
    settings: Settings = make_settings()
    world = FakeWorld()
    alpha = make_channel(111, "alpha_group", "Alpha")
    beta = make_channel(222, "beta_group", "Beta")
    world.entities["alpha_group"] = alpha
    world.entities["beta_group"] = beta
    attempts = {"alpha": 0}

    def join_with_flood(client: FakeClient, request: Any) -> Any:
        if isinstance(request, JoinChannelRequest) and request.channel.id == 111:
            attempts["alpha"] += 1
            if attempts["alpha"] == 1:
                raise errors.FloodWaitError(request=None, capture=60)
        return _DEFAULT

    world.on_request = join_with_flood
    clock = MutableClock()
    async with worker_stack(settings, world, clock) as ctx:
        await ctx.service.add_links(f"{PUBLIC_URL}\n{PUBLIC_URL_2}")
        await ctx.service.start(telegram_connected=True, confirmed=True)
        ctx.worker.notify()

        state = await wait_for_state(
            ctx.service,
            lambda value: value.items[0].status == "rate_limited",
            message="rate limited item",
        )
        limited = state.items[0]
        assert limited.error_code == "flood_wait"
        assert limited.retry_at is not None
        assert limited.attempt_count == 1
        assert state.items[1].status == "pending"
        assert state.queue.status == "running"
        assert "get_entity:beta_group" not in world.calls

        await asyncio.sleep(0.12)
        state = await ctx.service.get_state()
        assert state.items[0].status == "rate_limited"
        assert state.items[1].status == "pending"
        assert attempts["alpha"] == 1
        assert "get_entity:beta_group" not in world.calls

        clock.advance(61)
        state = await wait_for_state(
            ctx.service,
            lambda value: value.queue.status == "completed",
            message="queue completion after retry delay",
        )
        assert [item.status for item in state.items] == ["joined", "joined"]
        assert state.items[0].attempt_count == 2
        assert state.items[0].retry_at is None
        assert attempts["alpha"] == 2
        alpha_joins = [
            index
            for index, call in enumerate(world.calls)
            if call == "JoinChannelRequest:111"
        ]
        beta_lookup = world.calls.index("get_entity:beta_group")
        assert len(alpha_joins) == 2
        assert alpha_joins[1] < beta_lookup

        events = await history_types(ctx.service)
        assert events.count("item_rate_limited") == 1
        assert events.count("queue_completed") == 1


async def test_fatal_auth_pauses_queue_and_invalidates_account(make_settings) -> None:
    settings: Settings = make_settings()
    world = FakeWorld()
    world.entities["alpha_group"] = make_channel(111, "alpha_group", "Alpha")
    world.entities["beta_group"] = make_channel(222, "beta_group", "Beta")
    world.join_errors[111] = errors.SessionRevokedError(request=None)
    clock = MutableClock()
    async with worker_stack(settings, world, clock) as ctx:
        await ctx.service.add_links(f"{PUBLIC_URL}\n{PUBLIC_URL_2}")
        await ctx.service.start(telegram_connected=True, confirmed=True)
        ctx.worker.notify()

        state = await wait_for_state(
            ctx.service,
            lambda value: value.queue.status == "paused"
            and value.items[0].status == "failed",
            message="fatal auth pause",
        )
        failed = state.items[0]
        assert failed.error_code == "session_revoked"
        assert "Reconnect" in (failed.error_message or "")
        assert state.items[1].status == "pending"
        assert "get_entity:beta_group" not in world.calls
        await wait_until(
            lambda: db_query(
                settings,
                "SELECT is_authorized FROM telegram_account WHERE id = 1",
            )
            == [(0,)],
            message="account invalidation",
        )
        status = await ctx.auth.get_status()
        assert status.connected is False
        await wait_until(
            lambda: world.clients[0].disconnected,
            message="client disconnect after fatal auth",
        )
        assert world.clients[0].disconnected is True

        events = await history_types(ctx.service)
        assert events.count("queue_paused") == 1
        assert "queue_completed" not in events
        paused_event = next(
            event
            for event in (await ctx.service.list_history(limit=50)).events
            if event.event_type == "queue_paused"
        )
        assert paused_event.details == {"reason": "session_revoked"}


async def test_worker_pauses_queue_when_session_is_rejected_before_join(make_settings) -> None:
    settings: Settings = make_settings()
    world = FakeWorld()
    world.entities["alpha_group"] = make_channel(111, "alpha_group", "Alpha")
    world.entities["beta_group"] = make_channel(222, "beta_group", "Beta")
    world.connect_error = errors.SessionRevokedError(request=None)
    clock = MutableClock()
    async with worker_stack(settings, world, clock) as ctx:
        await ctx.service.add_links(f"{PUBLIC_URL}\n{PUBLIC_URL_2}")
        await ctx.service.start(telegram_connected=True, confirmed=True)
        ctx.worker.notify()

        state = await wait_for_state(
            ctx.service,
            lambda value: value.queue.status == "paused"
            and value.items[0].status == "failed",
            message="connect failure pause",
        )
        assert state.items[0].error_code == "session_revoked"
        assert state.items[0].attempt_count == 1
        assert state.items[1].status == "pending"
        await wait_until(
            lambda: db_query(
                settings,
                "SELECT is_authorized FROM telegram_account WHERE id = 1",
            )
            == [(0,)],
            message="account invalidation after connect rejection",
        )
        await wait_until(
            lambda: world.clients[0].disconnected,
            message="client disconnect after connect rejection",
        )
        assert world.clients[0].disconnected is True
        events = await history_types(ctx.service)
        assert events.count("queue_paused") == 1


async def test_network_connect_failure_pauses_queue_without_invalidating_account(
    make_settings,
) -> None:
    settings: Settings = make_settings()
    world = FakeWorld()
    world.entities["alpha_group"] = make_channel(111, "alpha_group", "Alpha")
    world.connect_error = ConnectionError("SECRET SOCKET DETAILS")
    clock = MutableClock()
    async with worker_stack(settings, world, clock) as ctx:
        await ctx.service.add_links(PUBLIC_URL)
        await ctx.service.start(telegram_connected=True, confirmed=True)
        ctx.worker.notify()

        state = await wait_for_state(
            ctx.service,
            lambda value: value.queue.status == "paused"
            and value.items[0].status == "failed",
            message="network failure pause",
        )
        failed = state.items[0]
        assert failed.error_code == "network_error"
        assert "SECRET" not in (failed.error_message or "")
        assert db_query(
            settings,
            "SELECT is_authorized FROM telegram_account WHERE id = 1",
        ) == [(1,)]
        status = await ctx.auth.get_status()
        assert status.connected is True
        assert "JoinChannelRequest:111" not in world.calls
        paused_event = next(
            event
            for event in (await ctx.service.list_history(limit=50)).events
            if event.event_type == "queue_paused"
        )
        assert paused_event.details == {"reason": "network_error"}


async def test_recovered_processing_item_checks_membership_before_retry(make_settings) -> None:
    settings: Settings = make_settings()
    world = FakeWorld()
    world.entities["alpha_group"] = make_channel(111, "alpha_group", "Alpha")
    # Telegram actually accepted the join before the app crashed.
    world.members.add(("channel", 111))
    clock = MutableClock()
    async with worker_stack(
        settings,
        world,
        clock,
        recover=False,
        start_worker=False,
    ) as ctx:
        await ctx.service.add_links(PUBLIC_URL)
        added = await ctx.service.get_state()
        item_id = added.items[0].id
        queue_id = added.queue.id
        db_execute(
            settings,
            "UPDATE queues SET status = 'running', started_at = '2026-01-01T00:00:00+00:00' "
            "WHERE id = ?",
            (queue_id,),
        )
        db_execute(
            settings,
            "UPDATE queue_items SET status = 'processing', attempt_count = 1 WHERE id = ?",
            (item_id,),
        )

        await ctx.service.recover_interrupted()
        state = await ctx.service.get_state()
        assert state.queue.status == "paused"
        assert state.queue.paused_at is not None
        assert state.items[0].status == "pending"
        assert state.items[0].attempt_count == 1
        events = await history_types(ctx.service)
        assert events.count("item_recovered") == 1
        assert events.count("queue_recovered") == 1

        ctx.worker.start()
        await asyncio.sleep(0.05)
        assert world.clients == []
        state = await ctx.service.get_state()
        assert state.queue.status == "paused"
        assert state.items[0].status == "pending"

        await ctx.service.resume(telegram_connected=True)
        ctx.worker.notify()
        state = await wait_for_state(
            ctx.service,
            lambda value: value.queue.status == "completed",
            message="recovered item completion",
        )
        item = state.items[0]
        assert item.status == "already_joined"
        assert item.attempt_count == 2
        assert item.error_code is None
        assert "GetParticipantRequest:111" in world.calls
        assert "JoinChannelRequest:111" not in world.calls


async def test_shutdown_waits_for_inflight_item_then_pauses_queue(make_settings) -> None:
    settings: Settings = make_settings()
    world = FakeWorld()
    alpha = make_channel(111, "alpha_group", "Alpha")
    world.entities["alpha_group"] = alpha
    started = asyncio.Event()
    release = asyncio.Event()

    async def gated_join(client: FakeClient, request: Any) -> Any:
        if isinstance(request, JoinChannelRequest):
            started.set()
            await release.wait()
            world.members.add(("channel", 111))
            return SimpleNamespace(chats=[alpha], updates=[])
        return _DEFAULT

    world.on_request = gated_join
    clock = MutableClock()
    async with worker_stack(settings, world, clock) as ctx:
        await ctx.service.add_links(PUBLIC_URL)
        await ctx.service.start(telegram_connected=True, confirmed=True)
        ctx.worker.notify()
        await asyncio.wait_for(started.wait(), timeout=5)

        shutdown_task = asyncio.create_task(ctx.worker.shutdown())
        await asyncio.sleep(0.05)
        assert not shutdown_task.done()
        assert world.clients[0].disconnected is False
        assert (await ctx.service.get_state()).items[0].status == "processing"

        release.set()
        await asyncio.wait_for(shutdown_task, timeout=5)
        state = await ctx.service.get_state()
        assert state.items[0].status == "joined"
        assert state.queue.status == "running"
        assert world.clients[0].disconnected is True

        await ctx.service.shutdown()
        state = await ctx.service.get_state()
        assert state.queue.status == "paused"
        events = await history_types(ctx.service)
        assert events.index("item_joined") < events.index("queue_paused_on_shutdown")


async def test_unstarted_claim_release_returns_item_to_pending(make_settings) -> None:
    settings: Settings = make_settings()
    world = FakeWorld()
    world.entities["alpha_group"] = make_channel(111, "alpha_group", "Alpha")
    clock = MutableClock()
    async with worker_stack(
        settings,
        world,
        clock,
        start_worker=False,
    ) as ctx:
        await ctx.service.add_links(PUBLIC_URL)
        await ctx.service.start(telegram_connected=True, confirmed=True)
        step = await ctx.service.worker_next(now=clock())
        assert step.kind == "process"
        assert step.claim is not None
        claimed = await ctx.service.get_state()
        assert claimed.items[0].status == "processing"
        assert claimed.items[0].attempt_count == 1

        released = await ctx.service.release_claim(step.claim, now=clock())
        assert released is True
        state = await ctx.service.get_state()
        assert state.items[0].status == "pending"
        assert state.items[0].attempt_count == 0
        assert "item_failed" not in await history_types(ctx.service)

        again = await ctx.service.release_claim(step.claim, now=clock())
        assert again is False


# --------------------------------------------------------------- API + worker


def test_api_queue_runs_through_real_worker_and_hides_secrets(make_settings, token) -> None:
    settings: Settings = make_settings()
    world = FakeWorld()
    world.entities["alpha_group"] = make_channel(111, "alpha_group", "Alpha")
    secret_channel = make_channel(333, "secret_group", "Secret Group")
    world.invite_checks[INVITE_SECRET] = types.ChatInviteAlready(chat=secret_channel)
    clock = MutableClock()
    app = create_app(
        settings,
        telegram_client_factory=world.factory,
        queue_worker_factory=lambda queue, auth: QueueWorker(
            queue,
            auth,
            now=clock,
            wait_cap_seconds=0.02,
            shutdown_timeout=2.0,
        ),
    )
    headers = {TOKEN_HEADER_NAME: token}
    with TestClient(app, base_url="http://127.0.0.1") as client:
        added = client.post(
            "/api/v1/queue/links",
            json={"text": f"{PUBLIC_URL}\n{INVITE_URL}"},
            headers=headers,
        )
        assert added.status_code == 200, added.text
        seed_connected_account(settings)

        declined = client.post(
            "/api/v1/queue/start",
            json={"confirmed": False},
            headers=headers,
        )
        assert declined.status_code == 400
        assert declined.json()["detail"]["code"] == "confirmation_required"
        time.sleep(0.05)
        assert world.clients == []
        assert client.get("/api/v1/queue", headers=headers).json()["queue"]["status"] == "idle"

        started = client.post(
            "/api/v1/queue/start",
            json={"confirmed": True},
            headers=headers,
        )
        assert started.status_code == 200, started.text

        deadline = time.time() + 5.0
        state = started.json()
        while time.time() < deadline:
            state = client.get("/api/v1/queue", headers=headers).json()
            if state["queue"]["status"] in {"completed", "paused", "stopped"}:
                break
            time.sleep(0.02)
        assert state["queue"]["status"] == "completed", state
        assert [item["status"] for item in state["items"]] == ["joined", "already_joined"]
        assert state["items"][1]["display"] == "t.me/+••••3456"
        assert INVITE_SECRET not in json.dumps(state)
        history = client.get("/api/v1/history", headers=headers)
        assert history.status_code == 200
        history_body = history.json()
        assert INVITE_SECRET not in history.text
        event_types = [event["event_type"] for event in history_body["events"]]
        assert "item_joined" in event_types
        assert "item_already_joined" in event_types
        assert "queue_completed" in event_types
        assert len(world.clients) == 1
        assert world.clients[0].disconnected is True

    assert INVITE_SECRET not in history.text
    for path in settings.database_dir.glob("telejoin.db*"):
        assert INVITE_SECRET.encode("utf-8") not in path.read_bytes(), path.name
    for path in settings.logs_dir.glob("*"):
        if path.is_file():
            assert INVITE_SECRET.encode("utf-8") not in path.read_bytes(), path.name
