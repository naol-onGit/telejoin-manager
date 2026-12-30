"""Tests for the persistent link queue, review flow, lifecycle, and history.

These tests use Windows DPAPI through the shared encrypted-storage key, so
they run on Windows only. No real Telegram connection is made.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.queue_service import (
    INVITE_URL_PURPOSE,
    TERMINAL_STATUSES,
)
from app.services.security_service import TOKEN_HEADER_NAME
from app.services.session_crypto import ProtectedKeyStore, SecretCipher

pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Queue encryption uses Windows DPAPI",
)

INVITE_HASH = "AbCdEf123456"
INVITE_URL = f"https://t.me/+{INVITE_HASH}"
PUBLIC_URL = "https://t.me/alpha_group"
PUBLIC_URL_2 = "https://t.me/beta_group"


def make_app(settings: Settings):
    """Create the app with a non-processing worker for queue API tests."""

    return create_app(
        settings,
        queue_worker_factory=lambda _queue, _auth: StubWorker(),
    )


class StubWorker:
    """Records notifications without contacting Telegram."""

    def __init__(self) -> None:
        self.started = False
        self.notifications = 0
        self.shutdown_calls = 0

    def start(self) -> None:
        self.started = True

    def notify(self) -> None:
        self.notifications += 1

    async def shutdown(self) -> None:
        self.shutdown_calls += 1


@pytest.fixture
def api(make_settings, token):
    settings: Settings = make_settings()
    app = make_app(settings)
    headers = {TOKEN_HEADER_NAME: token}
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield SimpleNamespace(client=client, settings=settings, app=app, headers=headers)


def db_execute(settings: Settings, sql: str, params: tuple[Any, ...] = ()) -> None:
    connection = sqlite3.connect(str(settings.database_path), timeout=5)
    try:
        connection.execute(sql, params)
        connection.commit()
    finally:
        connection.close()


def db_query(settings: Settings, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    connection = sqlite3.connect(str(settings.database_path), timeout=5)
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()


def review(api, text: str):
    return api.client.post(
        "/api/v1/queue/links/preview",
        json={"text": text},
        headers=api.headers,
    )


def add(api, text: str):
    return api.client.post(
        "/api/v1/queue/links",
        json={"text": text},
        headers=api.headers,
    )


def queue_state(api):
    response = api.client.get("/api/v1/queue", headers=api.headers)
    assert response.status_code == 200, response.text
    return response.json()


def history(api, **params):
    response = api.client.get("/api/v1/history", params=params, headers=api.headers)
    assert response.status_code == 200, response.text
    return response.json()


def error_detail(response) -> dict[str, Any]:
    body = response.json()
    assert "detail" in body, body
    return body["detail"]


def mark_telegram_connected(api) -> None:
    """Simulate the post-Milestone-4 connected state without contacting Telegram."""

    # Adding a link first creates the shared key, so dummy Telegram files do not
    # trip the missing-key guard.
    if not api.settings.session_key_path.is_file():
        ProtectedKeyStore(api.settings.session_key_path).get_or_create()
    api.settings.sessions_dir.mkdir(parents=True, exist_ok=True)
    api.settings.config_dir.mkdir(parents=True, exist_ok=True)
    api.settings.telegram_session_path.write_bytes(b"dummy-encrypted-session")
    api.settings.telegram_credentials_path.write_bytes(b"dummy-encrypted-credentials")
    db_execute(
        api.settings,
        (
            "INSERT OR REPLACE INTO telegram_account "
            "(id, telegram_user_id, username, display_name, phone_masked, session_file, "
            "is_authorized, account_kind, connection_status, connected_at, "
            "last_verified_at, created_at, updated_at) "
            "VALUES (1, 123456, 'alice', 'Alice Example', '+14***23', 'telegram.session.enc', "
            "1, 'telegram', 'connected', '2026-01-01T00:00:00+00:00', "
            "'2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00', "
            "'2026-01-01T00:00:00+00:00')"
        ),
    )


# ------------------------------------------------------------------ access


def test_queue_endpoints_require_token(api) -> None:
    assert api.client.get("/api/v1/queue").status_code == 401
    assert api.client.get("/api/v1/history").status_code == 401
    assert (
        api.client.post("/api/v1/queue/links", json={"text": PUBLIC_URL}).status_code == 401
    )
    assert api.client.post("/api/v1/queue/start").status_code == 401


def test_initial_queue_is_empty(api) -> None:
    state = queue_state(api)

    assert state["queue"] is None
    assert state["items"] == []
    assert state["total"] == 0
    assert state["counts"] == {
        "pending": 0,
        "processing": 0,
        "joined": 0,
        "already_joined": 0,
        "approval_required": 0,
        "invalid": 0,
        "expired": 0,
        "failed": 0,
        "rate_limited": 0,
    }
    assert history(api)["events"] == []


# ------------------------------------------------------------ preview/add


def test_preview_classifies_links_without_persisting(api) -> None:
    batch = "\n".join(
        [
            PUBLIC_URL,
            "https://t.me/alpha_group",
            INVITE_URL,
            f"https://t.me/joinchat/{INVITE_HASH}",
            "https://example.com/alpha_group",
            "not-a-link",
        ]
    )

    response = review(api, batch)

    assert response.status_code == 200, response.text
    body = response.json()
    statuses = [entry["status"] for entry in body["entries"]]
    assert statuses == [
        "ready",
        "duplicate_batch",
        "ready",
        "duplicate_batch",
        "invalid",
        "invalid",
    ]
    assert body["summary"] == {
        "total": 6,
        "ready": 2,
        "duplicate_batch": 2,
        "duplicate_queue": 0,
        "invalid": 2,
    }
    assert body["entries"][0]["display"] == "t.me/alpha_group"
    assert body["entries"][2]["display"] == "t.me/+••••3456"
    assert INVITE_HASH not in response.text
    assert queue_state(api)["total"] == 0
    assert history(api)["events"] == []


def test_add_links_stores_public_plaintext_and_private_encrypted(api) -> None:
    batch = "\n".join(
        [
            PUBLIC_URL,
            INVITE_URL,
            "https://t.me/ALPHA_GROUP",
            "https://example.com/ignored",
        ]
    )

    response = add(api, batch)

    assert response.status_code == 200, response.text
    body = response.json()
    assert [entry["status"] for entry in body["entries"]] == [
        "added",
        "added",
        "duplicate_batch",
        "invalid",
    ]
    assert body["summary"] == {
        "total": 4,
        "added": 2,
        "duplicate_batch": 1,
        "duplicate_queue": 0,
        "invalid": 1,
    }
    assert INVITE_HASH not in response.text

    state = body["queue"]
    assert state["queue"]["status"] == "idle"
    assert state["total"] == 2
    assert state["counts"]["pending"] == 2
    assert state["items"][0]["display"] == "t.me/alpha_group"
    assert state["items"][0]["public_username"] == "alpha_group"
    assert state["items"][0]["normalized_url"] == PUBLIC_URL
    assert state["items"][0]["status"] == "pending"
    assert state["items"][1]["display"] == "t.me/+••••3456"
    assert state["items"][1]["link_type"] == "private_invite"
    assert state["items"][1]["public_username"] is None
    assert state["items"][1]["normalized_url"] is None
    assert INVITE_HASH not in str(state)

    rows = db_query(
        api.settings,
        "SELECT link_type, normalized_url, public_username, invite_url_encrypted, fingerprint "
        "FROM queue_items ORDER BY position",
    )
    assert rows[0][0] == "public_username"
    assert rows[0][1] == PUBLIC_URL
    assert rows[0][2] == "alpha_group"
    assert rows[0][3] is None
    assert len(rows[0][4]) == 64
    assert rows[1][0] == "private_invite"
    assert rows[1][1] is None
    assert rows[1][2] is None
    encrypted = rows[1][3]
    assert encrypted and encrypted != INVITE_URL
    assert len(rows[1][4]) == 64
    assert rows[0][4] != rows[1][4]

    cipher = SecretCipher(ProtectedKeyStore(api.settings.session_key_path))
    assert cipher.decrypt(encrypted, purpose=INVITE_URL_PURPOSE) == INVITE_URL

    # Plaintext invite hash must not appear anywhere in the database directory.
    for path in api.settings.database_dir.glob("telejoin.db*"):
        assert INVITE_HASH.encode("utf-8") not in path.read_bytes(), path.name

    events = history(api)["events"]
    assert len(events) == 1
    assert events[0]["event_type"] == "links_added"
    assert events[0]["details"]["added"] == 2
    assert INVITE_HASH not in str(events)

    log_text = (api.settings.logs_dir / "backend.log").read_text(encoding="utf-8")
    assert INVITE_HASH not in log_text
    assert PUBLIC_URL not in log_text


def test_duplicate_detection_persists_across_batches_and_restart(make_settings) -> None:
    settings: Settings = make_settings()
    headers = {TOKEN_HEADER_NAME: settings.token.get_secret_value()}
    first_app = make_app(settings)
    with TestClient(first_app, base_url="http://127.0.0.1") as client:
        first = client.post(
            "/api/v1/queue/links",
            json={"text": f"{PUBLIC_URL}\n{INVITE_URL}"},
            headers=headers,
        )
        assert first.status_code == 200, first.text

    second_app = make_app(settings)
    with TestClient(second_app, base_url="http://127.0.0.1") as client:
        preview = client.post(
            "/api/v1/queue/links/preview",
            json={"text": f"{PUBLIC_URL}\n{INVITE_URL}\n{PUBLIC_URL_2}"},
            headers=headers,
        )
        assert preview.status_code == 200, preview.text
        assert [entry["status"] for entry in preview.json()["entries"]] == [
            "duplicate_queue",
            "duplicate_queue",
            "ready",
        ]

        added = client.post(
            "/api/v1/queue/links",
            json={"text": f"{PUBLIC_URL}\n{INVITE_URL}\n{PUBLIC_URL_2}"},
            headers=headers,
        )
        assert added.status_code == 200, added.text
        body = added.json()
        assert [entry["status"] for entry in body["entries"]] == [
            "duplicate_queue",
            "duplicate_queue",
            "added",
        ]
        assert body["summary"]["added"] == 1
        assert body["summary"]["duplicate_queue"] == 2
        assert body["queue"]["total"] == 3
        assert [item["public_username"] for item in body["queue"]["items"]] == [
            "alpha_group",
            None,
            "beta_group",
        ]


def test_batch_limits_and_validation_errors(api) -> None:
    fifty = "\n".join(f"https://t.me/group_{index:02d}" for index in range(50))
    response = add(api, fifty)
    assert response.status_code == 200, response.text
    assert response.json()["summary"]["added"] == 50

    too_many = fifty + "\nhttps://t.me/group_50"
    for operation in (review, add):
        rejected = operation(api, too_many)
        assert rejected.status_code == 400
        detail = error_detail(rejected)
        assert detail["code"] == "too_many_links"
        assert "50" in detail["message"]

    empty = review(api, "   ")
    assert empty.status_code == 400
    assert error_detail(empty)["code"] == "empty_input"

    missing = api.client.post("/api/v1/queue/links/preview", json={}, headers=api.headers)
    assert missing.status_code == 422


def test_all_invalid_batch_does_not_create_queue(api) -> None:
    response = add(api, "https://example.com/nope\nhttps://t.me/abc")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"]["added"] == 0
    assert body["summary"]["invalid"] == 2
    assert body["queue"]["queue"] is None
    assert queue_state(api)["queue"] is None
    assert history(api)["events"] == []


# -------------------------------------------------------- lifecycle control


def test_start_requires_existing_queue_connected_account_and_pending(api) -> None:
    missing = api.client.post(
        "/api/v1/queue/start", json={"confirmed": True}, headers=api.headers
    )
    assert missing.status_code == 409

    add(api, PUBLIC_URL)
    without_account = api.client.post(
        "/api/v1/queue/start", json={"confirmed": True}, headers=api.headers
    )
    assert without_account.status_code == 409
    assert error_detail(without_account)["code"] == "telegram_not_connected"
    assert queue_state(api)["queue"]["status"] == "idle"

    mark_telegram_connected(api)
    item_id = queue_state(api)["items"][0]["id"]
    db_execute(
        api.settings,
        "UPDATE queue_items SET status = 'joined' WHERE id = ?",
        (item_id,),
    )
    no_pending = api.client.post(
        "/api/v1/queue/start", json={"confirmed": True}, headers=api.headers
    )
    assert no_pending.status_code == 409
    assert error_detail(no_pending)["code"] == "queue_empty"


def test_start_requires_explicit_confirmation(api) -> None:
    add(api, PUBLIC_URL)
    mark_telegram_connected(api)
    worker: StubWorker = api.app.state.queue_worker
    notifications = worker.notifications

    no_body = api.client.post("/api/v1/queue/start", headers=api.headers)
    assert no_body.status_code == 400
    detail = error_detail(no_body)
    assert detail["code"] == "confirmation_required"
    assert "Telegram limits" in detail["hint"]

    empty_body = api.client.post("/api/v1/queue/start", json={}, headers=api.headers)
    assert empty_body.status_code == 400
    assert error_detail(empty_body)["code"] == "confirmation_required"

    declined = api.client.post(
        "/api/v1/queue/start", json={"confirmed": False}, headers=api.headers
    )
    assert declined.status_code == 400
    assert error_detail(declined)["code"] == "confirmation_required"

    malformed = api.client.post(
        "/api/v1/queue/start", json={"confirmed": "true"}, headers=api.headers
    )
    assert malformed.status_code == 422

    assert queue_state(api)["queue"]["status"] == "idle"
    assert worker.notifications == notifications


def test_start_allows_queue_with_only_rate_limited_items(api) -> None:
    add(api, PUBLIC_URL)
    mark_telegram_connected(api)
    db_execute(
        api.settings,
        "UPDATE queue_items SET status = 'rate_limited', error_code = 'flood_wait', "
        "retry_at = '2099-01-01T00:00:00+00:00'",
    )

    response = api.client.post(
        "/api/v1/queue/start", json={"confirmed": True}, headers=api.headers
    )

    assert response.status_code == 200, response.text
    assert response.json()["queue"]["status"] == "running"


def test_lifecycle_transitions_and_history(api) -> None:
    add(api, f"{PUBLIC_URL}\n{PUBLIC_URL_2}")
    mark_telegram_connected(api)
    worker: StubWorker = api.app.state.queue_worker
    assert worker.started is True
    notifications = worker.notifications

    started = api.client.post(
        "/api/v1/queue/start", json={"confirmed": True}, headers=api.headers
    )
    assert started.status_code == 200, started.text
    assert started.json()["queue"]["status"] == "running"
    assert started.json()["queue"]["started_at"] is not None
    assert worker.notifications == notifications + 1

    duplicate_start = api.client.post(
        "/api/v1/queue/start", json={"confirmed": True}, headers=api.headers
    )
    assert duplicate_start.status_code == 409
    assert error_detail(duplicate_start)["code"] == "invalid_transition"

    paused = api.client.post("/api/v1/queue/pause", headers=api.headers)
    assert paused.status_code == 200, paused.text
    assert paused.json()["queue"]["status"] == "paused"
    assert paused.json()["queue"]["paused_at"] is not None

    assert api.client.post("/api/v1/queue/pause", headers=api.headers).status_code == 409
    assert (
        api.client.post(
            "/api/v1/queue/start", json={"confirmed": True}, headers=api.headers
        ).status_code
        == 409
    )

    resumed = api.client.post("/api/v1/queue/resume", headers=api.headers)
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["queue"]["status"] == "running"
    assert resumed.json()["queue"]["paused_at"] is None

    stopped = api.client.post("/api/v1/queue/stop", headers=api.headers)
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["queue"]["status"] == "stopped"
    assert stopped.json()["queue"]["stopped_at"] is not None

    assert api.client.post("/api/v1/queue/stop", headers=api.headers).status_code == 409
    assert api.client.post("/api/v1/queue/resume", headers=api.headers).status_code == 409

    restarted = api.client.post(
        "/api/v1/queue/start", json={"confirmed": True}, headers=api.headers
    )
    assert restarted.status_code == 200, restarted.text
    assert restarted.json()["queue"]["status"] == "running"

    events = history(api)["events"]
    event_types = [event["event_type"] for event in events]
    assert event_types[:5] == [
        "queue_started",
        "queue_stopped",
        "queue_resumed",
        "queue_paused",
        "queue_started",
    ]
    assert events[0]["message"].startswith("Queue started with 2 pending link(s)")
    assert all("AbCdEf" not in event["message"] for event in events)


def test_resume_requires_connected_account(api) -> None:
    add(api, PUBLIC_URL)
    mark_telegram_connected(api)
    assert (
        api.client.post(
            "/api/v1/queue/start", json={"confirmed": True}, headers=api.headers
        ).status_code
        == 200
    )
    assert api.client.post("/api/v1/queue/pause", headers=api.headers).status_code == 200
    db_execute(api.settings, "UPDATE telegram_account SET is_authorized = 0 WHERE id = 1")

    response = api.client.post("/api/v1/queue/resume", headers=api.headers)

    assert response.status_code == 409
    assert error_detail(response)["code"] == "telegram_not_connected"
    assert queue_state(api)["queue"]["status"] == "paused"


def test_lifecycle_requires_an_existing_queue(api) -> None:
    for path in ("/pause", "/resume", "/stop"):
        response = api.client.post(f"/api/v1/queue{path}", headers=api.headers)
        assert response.status_code == 409
        assert error_detail(response)["code"] == "queue_empty"


def test_adding_links_to_completed_queue_reopens_it_idle(api) -> None:
    add(api, PUBLIC_URL)
    db_execute(
        api.settings,
        "UPDATE queues SET status = 'completed', completed_at = '2026-01-01T00:00:00+00:00'",
    )

    response = add(api, PUBLIC_URL_2)

    assert response.status_code == 200, response.text
    queue = response.json()["queue"]["queue"]
    assert queue["status"] == "idle"
    assert queue["completed_at"] is None


# --------------------------------------------------------- retry / remove


def test_retry_allowed_only_for_retryable_statuses(api) -> None:
    add(api, f"{PUBLIC_URL}\n{PUBLIC_URL_2}\nhttps://t.me/gamma_group")
    items = queue_state(api)["items"]
    first_id = items[0]["id"]

    pending_retry = api.client.post(f"/api/v1/queue/items/{first_id}/retry", headers=api.headers)
    assert pending_retry.status_code == 409
    assert error_detail(pending_retry)["code"] == "not_retryable"

    db_execute(
        api.settings,
        "UPDATE queue_items SET status = 'failed', error_code = 'network_error', "
        "error_message = 'Could not reach Telegram', processed_at = '2026-01-01T00:00:00+00:00' "
        "WHERE id = ?",
        (first_id,),
    )
    db_execute(api.settings, "UPDATE queue_items SET status = 'joined' WHERE id = ?", (items[1]["id"],))
    db_execute(
        api.settings,
        "UPDATE queue_items SET status = 'rate_limited', error_code = 'flood_wait', "
        "retry_at = '2099-01-01T00:00:00+00:00' WHERE id = ?",
        (items[2]["id"],),
    )
    db_execute(
        api.settings,
        "UPDATE queues SET status = 'completed', completed_at = '2026-01-01T00:00:00+00:00'",
    )

    retried = api.client.post(f"/api/v1/queue/items/{first_id}/retry", headers=api.headers)
    assert retried.status_code == 200, retried.text
    body = retried.json()
    assert body["queue"]["status"] == "idle"
    assert body["queue"]["completed_at"] is None
    item = next(entry for entry in body["items"] if entry["id"] == first_id)
    assert item["status"] == "pending"
    assert item["error_code"] is None
    assert item["error_message"] is None
    assert item["retry_at"] is None
    assert item["processed_at"] is None
    assert item["attempt_count"] == 0

    joined_retry = api.client.post(
        f"/api/v1/queue/items/{items[1]['id']}/retry", headers=api.headers
    )
    assert joined_retry.status_code == 409
    assert error_detail(joined_retry)["code"] == "not_retryable"

    rate_limited_retry = api.client.post(
        f"/api/v1/queue/items/{items[2]['id']}/retry", headers=api.headers
    )
    assert rate_limited_retry.status_code == 200
    rate_item = next(
        entry for entry in rate_limited_retry.json()["items"] if entry["id"] == items[2]["id"]
    )
    assert rate_item["status"] == "pending"
    assert rate_item["retry_at"] is None

    missing = api.client.post("/api/v1/queue/items/99999/retry", headers=api.headers)
    assert missing.status_code == 404
    assert error_detail(missing)["code"] == "item_not_found"

    events = history(api)["events"]
    retried_events = [event for event in events if event["event_type"] == "item_retried"]
    assert len(retried_events) == 2
    assert all(event["message"].startswith("Returned t.me/") for event in retried_events)


def test_processing_items_cannot_be_retried_or_removed(api) -> None:
    add(api, PUBLIC_URL)
    item_id = queue_state(api)["items"][0]["id"]
    db_execute(api.settings, "UPDATE queue_items SET status = 'processing' WHERE id = ?", (item_id,))

    retry = api.client.post(f"/api/v1/queue/items/{item_id}/retry", headers=api.headers)
    remove = api.client.delete(f"/api/v1/queue/items/{item_id}", headers=api.headers)

    assert retry.status_code == 409
    assert error_detail(retry)["code"] == "item_processing"
    assert remove.status_code == 409
    assert error_detail(remove)["code"] == "item_processing"


def test_remove_item_keeps_invite_secret_out_of_history(api) -> None:
    add(api, f"{PUBLIC_URL}\n{INVITE_URL}")
    items = queue_state(api)["items"]
    private_id = items[1]["id"]

    removed = api.client.delete(f"/api/v1/queue/items/{private_id}", headers=api.headers)
    assert removed.status_code == 200, removed.text
    body = removed.json()
    assert body["total"] == 1
    assert [item["public_username"] for item in body["items"]] == ["alpha_group"]

    missing = api.client.delete(f"/api/v1/queue/items/{private_id}", headers=api.headers)
    assert missing.status_code == 404
    assert error_detail(missing)["code"] == "item_not_found"

    events = history(api)["events"]
    removal = next(event for event in events if event["event_type"] == "item_removed")
    assert removal["message"] == "Removed t.me/+••••3456 from the queue."
    assert INVITE_HASH not in str(events)
    assert removal["queue_item_id"] is None
    assert removal["details"]["item_id"] == private_id
    assert removal["details"]["previous_status"] == "pending"


def test_removing_last_item_from_active_queue_completes_it(api) -> None:
    add(api, PUBLIC_URL)
    mark_telegram_connected(api)
    item_id = queue_state(api)["items"][0]["id"]
    assert (
        api.client.post(
            "/api/v1/queue/start", json={"confirmed": True}, headers=api.headers
        ).status_code
        == 200
    )

    removed = api.client.delete(f"/api/v1/queue/items/{item_id}", headers=api.headers)

    assert removed.status_code == 200, removed.text
    queue = removed.json()["queue"]
    assert queue["status"] == "completed"
    assert queue["completed_at"] is not None
    assert removed.json()["total"] == 0


def test_completed_queue_returns_to_idle_when_emptied(api) -> None:
    add(api, PUBLIC_URL)
    item_id = queue_state(api)["items"][0]["id"]
    db_execute(
        api.settings,
        "UPDATE queues SET status = 'completed', completed_at = '2026-01-01T00:00:00+00:00'",
    )

    removed = api.client.delete(f"/api/v1/queue/items/{item_id}", headers=api.headers)

    assert removed.status_code == 200, removed.text
    queue = removed.json()["queue"]
    assert queue["status"] == "idle"
    assert queue["completed_at"] is None


def test_clear_completed_removes_only_finished_items(api) -> None:
    links = "\n".join(f"https://t.me/group_{index:02d}" for index in range(8))
    add(api, links)
    items = queue_state(api)["items"]
    finished = list(TERMINAL_STATUSES)
    for item, status in zip(items[:6], finished):
        db_execute(
            api.settings,
            "UPDATE queue_items SET status = ? WHERE id = ?",
            (status, item["id"]),
        )
    db_execute(api.settings, "UPDATE queue_items SET status = 'rate_limited' WHERE id = ?", (items[6]["id"],))
    # items[7] stays pending.

    response = api.client.post("/api/v1/queue/clear-completed", headers=api.headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["removed"] == 6
    state = body["state"]
    assert state["total"] == 2
    statuses = sorted(item["status"] for item in state["items"])
    assert statuses == ["pending", "rate_limited"]

    again = api.client.post("/api/v1/queue/clear-completed", headers=api.headers)
    assert again.status_code == 200
    assert again.json()["removed"] == 0
    assert again.json()["state"]["total"] == 2

    events = history(api)["events"]
    cleared = next(event for event in events if event["event_type"] == "completed_cleared")
    assert cleared["message"] == "Cleared 6 finished link(s) from the queue."
    assert cleared["details"] == {"removed": 6}


# ------------------------------------------------------ persistence/recovery


def test_startup_recovers_processing_items_and_running_queue(make_settings) -> None:
    settings: Settings = make_settings()
    headers = {TOKEN_HEADER_NAME: settings.token.get_secret_value()}
    first_app = make_app(settings)
    with TestClient(first_app, base_url="http://127.0.0.1") as client:
        added = client.post(
            "/api/v1/queue/links",
            json={"text": f"{PUBLIC_URL}\n{INVITE_URL}"},
            headers=headers,
        )
        assert added.status_code == 200, added.text
        items = added.json()["queue"]["items"]
        public_id, private_id = items[0]["id"], items[1]["id"]

    # Simulate an unclean stop while one item was mid-flight.
    db_execute(settings, "UPDATE queues SET status = 'running', paused_at = NULL")
    db_execute(
        settings,
        "UPDATE queue_items SET status = 'processing', error_code = 'old', attempt_count = 1 "
        "WHERE id = ?",
        (public_id,),
    )
    db_execute(
        settings,
        "UPDATE queue_items SET status = 'processing', attempt_count = 2 WHERE id = ?",
        (private_id,),
    )

    second_app = make_app(settings)
    with TestClient(second_app, base_url="http://127.0.0.1") as client:
        state = client.get("/api/v1/queue", headers=headers).json()
        assert state["queue"]["status"] == "paused"
        assert state["queue"]["paused_at"] is not None
        assert state["counts"]["processing"] == 0
        assert state["counts"]["pending"] == 2
        assert [item["status"] for item in state["items"]] == ["pending", "pending"]
        assert state["items"][0]["error_code"] is None
        assert state["items"][0]["attempt_count"] == 1
        assert state["items"][1]["attempt_count"] == 2

        events = client.get("/api/v1/history", headers=headers).json()["events"]
        recovered_types = [event["event_type"] for event in events]
        assert recovered_types.count("item_recovered") == 2
        assert recovered_types.count("queue_recovered") == 1
        recovered_messages = [
            event["message"] for event in events if event["event_type"] == "item_recovered"
        ]
        assert "Returned t.me/alpha_group to pending" in recovered_messages[1]
        assert "Returned t.me/+••••3456 to pending" in recovered_messages[0]
        assert INVITE_HASH not in str(events)


def test_clean_shutdown_pauses_running_queue_and_records_event(make_settings) -> None:
    settings: Settings = make_settings()
    headers = {TOKEN_HEADER_NAME: settings.token.get_secret_value()}
    first_app = make_app(settings)
    with TestClient(first_app, base_url="http://127.0.0.1") as client:
        added = client.post(
            "/api/v1/queue/links", json={"text": PUBLIC_URL}, headers=headers
        )
        assert added.status_code == 200
        # Mock the connected check by writing the same state the Telegram
        # service reports after a successful login.
        ProtectedKeyStore(settings.session_key_path).get_or_create()
        settings.telegram_session_path.write_bytes(b"dummy")
        settings.telegram_credentials_path.write_bytes(b"dummy")
        db_execute(
            settings,
            "INSERT OR REPLACE INTO telegram_account "
            "(id, telegram_user_id, display_name, is_authorized, account_kind, "
            "connection_status, created_at, updated_at) "
            "VALUES (1, 123, 'Alice', 1, 'telegram', 'connected', "
            "'2026-01-01', '2026-01-01')",
        )
        started = client.post(
            "/api/v1/queue/start", json={"confirmed": True}, headers=headers
        )
        assert started.status_code == 200, started.text

    rows = db_query(settings, "SELECT status FROM queues")
    assert rows == [("paused",)]
    events = db_query(settings, "SELECT event_type FROM activity_logs ORDER BY id DESC")
    assert events[0] == ("queue_paused_on_shutdown",)
    assert settings.telegram_session_path.exists()
    assert settings.telegram_credentials_path.exists()


# ----------------------------------------------------------- history / errors


def test_history_pagination_and_validation(api) -> None:
    for index in range(4):
        response = add(api, f"https://t.me/history_group_{index}")
        assert response.status_code == 200, response.text
    add(api, "https://t.me/history_group_0")  # duplicate, no new event

    page = history(api, limit=2, offset=0)
    assert page["total"] == 4
    assert page["limit"] == 2
    assert page["offset"] == 0
    assert len(page["events"]) == 2
    assert page["events"][0]["id"] > page["events"][1]["id"]

    second = history(api, limit=2, offset=2)
    assert len(second["events"]) == 2
    first_page_ids = {event["id"] for event in page["events"]}
    second_page_ids = {event["id"] for event in second["events"]}
    assert first_page_ids.isdisjoint(second_page_ids)
    assert len(first_page_ids | second_page_ids) == 4

    assert api.client.get("/api/v1/history?limit=0", headers=api.headers).status_code == 422
    assert api.client.get("/api/v1/history?limit=201", headers=api.headers).status_code == 422
    assert api.client.get("/api/v1/history?offset=-1", headers=api.headers).status_code == 422


def test_missing_key_is_never_replaced_over_existing_items(make_settings) -> None:
    settings: Settings = make_settings()
    headers = {TOKEN_HEADER_NAME: settings.token.get_secret_value()}
    first_app = make_app(settings)
    with TestClient(first_app, base_url="http://127.0.0.1") as client:
        assert (
            client.post("/api/v1/queue/links", json={"text": PUBLIC_URL}, headers=headers).status_code
            == 200
        )
        assert settings.session_key_path.is_file()
    settings.session_key_path.unlink()

    second_app = make_app(settings)
    with TestClient(second_app, base_url="http://127.0.0.1") as client:
        preview = client.post(
            "/api/v1/queue/links/preview", json={"text": PUBLIC_URL_2}, headers=headers
        )
        added = client.post(
            "/api/v1/queue/links", json={"text": PUBLIC_URL_2}, headers=headers
        )

        assert preview.status_code == 500
        assert error_detail(preview)["code"] == "storage_error"
        assert added.status_code == 500
        assert error_detail(added)["code"] == "storage_error"
        assert not settings.session_key_path.exists()
        # Public-only queue state does not require decryption.
        state = client.get("/api/v1/queue", headers=headers)
        assert state.status_code == 200
        assert state.json()["total"] == 1


def test_missing_key_falls_back_to_generic_private_label(make_settings) -> None:
    settings: Settings = make_settings()
    headers = {TOKEN_HEADER_NAME: settings.token.get_secret_value()}
    first_app = make_app(settings)
    with TestClient(first_app, base_url="http://127.0.0.1") as client:
        assert (
            client.post(
                "/api/v1/queue/links", json={"text": INVITE_URL}, headers=headers
            ).status_code
            == 200
        )
    settings.session_key_path.unlink()

    second_app = make_app(settings)
    with TestClient(second_app, base_url="http://127.0.0.1") as client:
        state = client.get("/api/v1/queue", headers=headers)

        assert state.status_code == 200
        body = state.json()
        assert body["items"][0]["display"] == "private invite"
        assert body["items"][0]["normalized_url"] is None
        assert INVITE_HASH not in state.text
        assert not settings.session_key_path.exists()

        # Mutations that need the HMAC key fail rather than minting a new one.
        added = client.post(
            "/api/v1/queue/links", json={"text": PUBLIC_URL_2}, headers=headers
        )
        assert added.status_code == 500
        assert error_detail(added)["code"] == "storage_error"
        assert not settings.session_key_path.exists()
