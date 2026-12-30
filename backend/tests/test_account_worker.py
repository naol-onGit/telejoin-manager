"""Multi-account queue worker tests: client switching, rate limits, auth.

No network connection is made. A compact fake Telethon client is used for two
independently signed-in accounts, each with its own encrypted session file.
"""

from __future__ import annotations

import asyncio
import inspect
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from telethon import errors, types
from telethon.tl.functions.channels import GetParticipantRequest, JoinChannelRequest

from app.config import Settings
from app.database import create_database_engine, create_session_factory
from app.services.collected_link_service import CollectedLinkService
from app.services.migration_service import run_migrations
from app.services.queue_service import QueueService
from app.services.telegram_auth_service import TelegramAuthService
from app.workers.queue_worker import QueueWorker

from v2_helpers import db_query, seed_account  # noqa: E402

pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Worker integration tests use Windows DPAPI-protected session storage",
)

SESSION_ALICE = "SESSION-ALICE-0123456789abcdef"
SESSION_BOB = "SESSION-BOB-0123456789abcdef"


class FixedClock:
    def __init__(self) -> None:
        self.current = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.current

    def advance(self, seconds: int) -> None:
        from datetime import timedelta

        self.current = self.current + timedelta(seconds=seconds)


def make_channel(channel_id: int, username: str, title: str) -> types.Channel:
    return types.Channel(
        id=channel_id,
        title=title,
        photo=types.ChatPhotoEmpty(),
        date=None,
        username=username,
        megagroup=True,
        access_hash=1000 + channel_id,
    )


class AccountWorld:
    """Shared Telegram state; membership and failures are per-session."""

    def __init__(self) -> None:
        self.entities: dict[str, Any] = {}
        self.members: set[tuple[str, int]] = set()
        self.join_errors: dict[tuple[str, int], BaseException] = {}
        self.clients: list[AccountClient] = []

    def factory(self, session_string: str, api_id: int, api_hash: str) -> AccountClient:
        client = AccountClient(self, session_string, api_id, api_hash)
        self.clients.append(client)
        return client


class AccountClient:
    def __init__(
        self,
        world: AccountWorld,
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
        self.actions: list[str] = []

    async def connect(self) -> None:
        self.connected = True
        self.actions.append("connect")

    async def disconnect(self) -> None:
        self.connected = False
        self.disconnected = True
        self.disconnect_calls += 1
        self.actions.append("disconnect")

    async def get_entity(self, peer: str) -> Any:
        cleaned = str(peer).lstrip("@").lower()
        self.actions.append(f"get_entity:{cleaned}")
        if cleaned in self.world.entities:
            return self.world.entities[cleaned]
        raise ValueError("unknown username")

    async def __call__(self, request: Any) -> Any:
        if isinstance(request, GetParticipantRequest):
            channel_id = int(request.channel.id)
            self.actions.append(f"participant:{channel_id}")
            if (self.session_string, channel_id) in self.world.members:
                return SimpleNamespace(participant=SimpleNamespace(user_id=1))
            raise errors.UserNotParticipantError(request=None)
        if isinstance(request, JoinChannelRequest):
            channel = request.channel
            channel_id = int(channel.id)
            self.actions.append(f"join:{channel_id}")
            error = self.world.join_errors.get((self.session_string, channel_id))
            if error is not None:
                raise error
            self.world.members.add((self.session_string, channel_id))
            return SimpleNamespace(chats=[channel], updates=[])
        raise AssertionError(f"Unexpected request: {type(request).__name__}")


@asynccontextmanager
async def worker_context(settings: Settings, world: AccountWorld, clock: FixedClock):
    settings.ensure_directories()
    run_migrations(settings.database_path, settings.backups_dir, keep_backups=settings.backup_keep)
    seed_account(settings, 1, "alice", connected=True, session_string=SESSION_ALICE)
    seed_account(settings, 2, "bob", connected=True, session_string=SESSION_BOB)
    engine = create_database_engine(settings.database_path)
    session_factory = create_session_factory(engine)
    auth = TelegramAuthService(settings, session_factory, client_factory=world.factory)
    links = CollectedLinkService(settings, session_factory, telegram_auth=auth)
    queue = QueueService(settings, session_factory)
    worker = QueueWorker(
        queue,
        auth,
        now=clock,
        wait_cap_seconds=0.02,
        shutdown_timeout=2.0,
    )
    worker.start()
    context = SimpleNamespace(
        settings=settings,
        world=world,
        clock=clock,
        engine=engine,
        session_factory=session_factory,
        auth=auth,
        links=links,
        queue=queue,
        worker=worker,
    )
    try:
        yield context
    finally:
        await worker.shutdown(timeout=2.0)
        await engine.dispose()


async def add_active_link(
    ctx: Any,
    account_id: int,
    username: str,
) -> int:
    result = await ctx.links.add_links(account_id, f"https://t.me/{username}")
    entry = result.entries[0]
    assert entry.link_id is not None
    await ctx.links.update_override(
        account_id,
        entry.link_id,
        status="active",
        note=None,
    )
    return entry.link_id


async def start_account_queue(
    ctx: Any,
    account_id: int,
    username: str,
) -> int:
    link_id = await add_active_link(ctx, account_id, username)
    added = await ctx.queue.add_collected_links(account_id, [link_id])
    assert added.summary["added"] == 1
    await ctx.queue.start(
        telegram_connected=True,
        confirmed=True,
        account_id=account_id,
    )
    ctx.worker.notify()
    return link_id


async def wait_for(predicate, *, timeout: float = 3.0, message: str = "condition"):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        result = predicate()
        if inspect.isawaitable(result):
            result = await result
        if result:
            return result
        if loop.time() > deadline:
            raise AssertionError(f"Timed out waiting for {message}")
        await asyncio.sleep(0.01)


async def test_worker_uses_each_account_session_and_disconnects_on_switch(
    make_settings,
) -> None:
    settings: Settings = make_settings()
    world = AccountWorld()
    world.entities["alpha_group"] = make_channel(101, "alpha_group", "Alpha")
    world.entities["beta_group"] = make_channel(102, "beta_group", "Beta")
    clock = FixedClock()
    async with worker_context(settings, world, clock) as ctx:
        await start_account_queue(ctx, 1, "alpha_group")
        await start_account_queue(ctx, 2, "beta_group")

        await wait_for(
            lambda: _both_queues_completed(ctx),
            message="both account queues to complete",
        )
        await wait_for(
            lambda: len(world.clients) == 2
            and all(client.disconnected for client in world.clients),
            message="both account clients to disconnect after completion",
        )

        assert world.clients, "worker never opened a Telegram client"
        assert [client.session_string for client in world.clients] == [
            SESSION_ALICE,
            SESSION_BOB,
        ]
        alice, bob = world.clients
        assert alice.actions[-1] == "disconnect"
        assert bob.actions[-1] == "disconnect"
        assert alice.disconnected is True
        assert bob.disconnected is True
        assert any(action.startswith("join:101") for action in alice.actions)
        assert not any(action.startswith("join:102") for action in alice.actions)
        assert any(action.startswith("join:102") for action in bob.actions)
        assert not any(action.startswith("join:101") for action in bob.actions)

        state_one = await ctx.queue.get_state(account_id=1)
        state_two = await ctx.queue.get_state(account_id=2)
        assert state_one.queue.status == "completed"
        assert state_two.queue.status == "completed"
        assert [item.status for item in state_one.items] == ["joined"]
        assert [item.status for item in state_two.items] == ["joined"]

        history_one = await ctx.queue.list_history(account_id=1, limit=50)
        history_two = await ctx.queue.list_history(account_id=2, limit=50)
        assert history_one.events
        assert history_two.events
        assert all(event.account_id == 1 for event in history_one.events)
        assert all(event.account_id == 2 for event in history_two.events)
        assert any(event.event_type == "queue_completed" for event in history_one.events)
        assert any(event.event_type == "queue_completed" for event in history_two.events)
        assert all(
            "alpha" not in (event.message or "") for event in history_two.events
        )
        assert all(
            "beta" not in (event.message or "") for event in history_one.events
        )
        assert db_query(
            settings,
            "SELECT id, is_authorized FROM telegram_account ORDER BY id",
        ) == [(1, 1), (2, 1)]


async def _both_queues_completed(ctx: Any) -> bool:
    state_one = await ctx.queue.get_state(account_id=1)
    state_two = await ctx.queue.get_state(account_id=2)
    return (
        state_one.queue is not None
        and state_one.queue.status == "completed"
        and state_two.queue is not None
        and state_two.queue.status == "completed"
    )


async def test_rate_limited_account_does_not_block_other_account(make_settings) -> None:
    settings: Settings = make_settings()
    world = AccountWorld()
    world.entities["alpha_group"] = make_channel(101, "alpha_group", "Alpha")
    world.entities["beta_group"] = make_channel(102, "beta_group", "Beta")
    world.join_errors[(SESSION_ALICE, 101)] = errors.FloodWaitError(
        request=None,
        capture=300,
    )
    clock = FixedClock()
    async with worker_context(settings, world, clock) as ctx:
        await start_account_queue(ctx, 1, "alpha_group")
        await start_account_queue(ctx, 2, "beta_group")

        async def beta_done_alpha_limited() -> bool:
            state_one = await ctx.queue.get_state(account_id=1)
            state_two = await ctx.queue.get_state(account_id=2)
            return (
                state_one.queue is not None
                and state_one.items[0].status == "rate_limited"
                and state_two.queue is not None
                and state_two.queue.status == "completed"
            )

        await wait_for(
            beta_done_alpha_limited,
            message="account 2 to complete while account 1 waits on flood limit",
        )

        state_one = await ctx.queue.get_state(account_id=1)
        state_two = await ctx.queue.get_state(account_id=2)
        assert state_one.queue.status == "running"
        limited = state_one.items[0]
        assert limited.status == "rate_limited"
        assert limited.error_code == "flood_wait"
        assert limited.retry_at is not None
        assert limited.attempt_count == 1
        assert [item.status for item in state_two.items] == ["joined"]
        assert [client.session_string for client in world.clients] == [
            SESSION_ALICE,
            SESSION_BOB,
        ]
        assert db_query(
            settings,
            "SELECT id, is_authorized FROM telegram_account ORDER BY id",
        ) == [(1, 1), (2, 1)]

        history_one = await ctx.queue.list_history(account_id=1, limit=50)
        history_two = await ctx.queue.list_history(account_id=2, limit=50)
        assert any(
            event.event_type == "item_rate_limited" for event in history_one.events
        )
        assert all(
            event.event_type != "item_rate_limited"
            for event in history_two.events
        )


async def test_fatal_auth_invalidates_only_claiming_account_and_other_account_proceeds(
    make_settings,
) -> None:
    settings: Settings = make_settings()
    world = AccountWorld()
    world.entities["alpha_group"] = make_channel(101, "alpha_group", "Alpha")
    world.entities["beta_group"] = make_channel(102, "beta_group", "Beta")
    world.join_errors[(SESSION_ALICE, 101)] = errors.AuthKeyInvalidError(
        request=None
    )
    clock = FixedClock()
    async with worker_context(settings, world, clock) as ctx:
        await start_account_queue(ctx, 1, "alpha_group")
        await start_account_queue(ctx, 2, "beta_group")

        async def alice_paused_bob_completed() -> bool:
            state_one = await ctx.queue.get_state(account_id=1)
            state_two = await ctx.queue.get_state(account_id=2)
            return (
                state_one.queue is not None
                and state_one.queue.status == "paused"
                and state_one.items[0].status == "failed"
                and state_two.queue is not None
                and state_two.queue.status == "completed"
            )

        await wait_for(
            alice_paused_bob_completed,
            message="account 1 to pause on revoked session and account 2 to finish",
        )

        state_one = await ctx.queue.get_state(account_id=1)
        state_two = await ctx.queue.get_state(account_id=2)
        failed = state_one.items[0]
        assert failed.error_code == "session_revoked"
        assert "Reconnect" in (failed.error_message or "")
        assert [item.status for item in state_two.items] == ["joined"]
        await wait_for(
            lambda: db_query(
                settings,
                "SELECT id, is_authorized, connection_status "
                "FROM telegram_account ORDER BY id",
            )
            == [(1, 0, "attention"), (2, 1, "connected")],
            message="only account 1 to be marked unauthorized",
        )

        history_one = await ctx.queue.list_history(account_id=1, limit=50)
        history_two = await ctx.queue.list_history(account_id=2, limit=50)
        paused = [
            event for event in history_one.events if event.event_type == "queue_paused"
        ]
        assert len(paused) == 1
        assert paused[0].account_id == 1
        assert paused[0].details == {"reason": "session_revoked"}
        assert all(event.account_id == 2 for event in history_two.events)
        assert all(
            event.event_type != "queue_paused" for event in history_two.events
        )
        assert any(
            event.event_type == "queue_completed" for event in history_two.events
        )

        alice, bob = world.clients
        assert alice.session_string == SESSION_ALICE
        assert bob.session_string == SESSION_BOB
        assert alice.actions[-1] == "disconnect" or alice.disconnect_calls >= 1
        await wait_for(
            lambda: alice.disconnected and bob.disconnected,
            message="both clients to disconnect after processing",
        )
