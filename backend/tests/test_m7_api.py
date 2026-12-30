"""Tests for Milestone 7 settings, dashboard analytics, history search, and exports."""

from __future__ import annotations

import csv
import io
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.security_service import TOKEN_HEADER_NAME

pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Queue encryption uses Windows DPAPI",
)

PUBLIC_URL = "https://t.me/alpha_group"
PUBLIC_URL_2 = "https://t.me/beta_group"
INVITE_URL = "https://t.me/+PrivateInvite123"


class StubWorker:
    def __init__(self) -> None:
        self.notifications = 0

    def start(self) -> None:
        pass

    def notify(self) -> None:
        self.notifications += 1

    async def shutdown(self) -> None:
        pass


def make_app(settings: Settings):
    return create_app(
        settings,
        queue_worker_factory=lambda _queue, _auth: StubWorker(),
    )


@pytest.fixture
def api(make_settings, token):
    settings: Settings = make_settings()
    app = make_app(settings)
    headers = {TOKEN_HEADER_NAME: token}
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield SimpleNamespace(client=client, settings=settings, headers=headers)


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


def add_links(api, text: str):
    response = api.client.post(
        "/api/v1/queue/links",
        json={"text": text},
        headers=api.headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def parse_csv(content: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(content)))


# ------------------------------------------------------------------ access


def test_m7_endpoints_require_token(api) -> None:
    assert api.client.get("/api/v1/settings").status_code == 401
    assert api.client.put("/api/v1/settings", json={}).status_code == 401
    assert api.client.get("/api/v1/dashboard").status_code == 401
    assert api.client.post("/api/v1/history/export", json={}).status_code == 401
    assert api.client.post("/api/v1/queue/export", json={}).status_code == 401


# ---------------------------------------------------------------- settings


def test_settings_defaults_and_update_persist(api) -> None:
    initial = api.client.get("/api/v1/settings", headers=api.headers)
    assert initial.status_code == 200
    assert initial.json() == {
        "theme": "system",
        "notifications_enabled": True,
        "notify_on_complete": True,
        "notify_on_attention": True,
    }

    updated = api.client.put(
        "/api/v1/settings",
        json={
            "theme": "light",
            "notifications_enabled": False,
            "notify_on_complete": True,
            "notify_on_attention": False,
        },
        headers=api.headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["theme"] == "light"
    assert updated.json()["notifications_enabled"] is False

    fetched = api.client.get("/api/v1/settings", headers=api.headers)
    assert fetched.status_code == 200
    assert fetched.json() == updated.json()

    rows = db_query(api.settings, "SELECT key FROM app_settings")
    assert rows == [("app_preferences",)]


def test_settings_survive_restart(make_settings, token) -> None:
    settings = make_settings()
    headers = {TOKEN_HEADER_NAME: token}
    with TestClient(make_app(settings), base_url="http://127.0.0.1") as client:
        response = client.put(
            "/api/v1/settings",
            json={
                "theme": "dark",
                "notifications_enabled": True,
                "notify_on_complete": False,
                "notify_on_attention": True,
            },
            headers=headers,
        )
        assert response.status_code == 200

    with TestClient(make_app(settings), base_url="http://127.0.0.1") as client:
        response = client.get("/api/v1/settings", headers=headers)
        assert response.status_code == 200
        assert response.json()["theme"] == "dark"
        assert response.json()["notify_on_complete"] is False


def test_settings_reject_invalid_payloads(api) -> None:
    invalid_payloads = [
        {"theme": "neon"},
        {"notifications_enabled": "yes"},
        {"notify_on_complete": 1},
        {"extra": True},
    ]
    for payload in invalid_payloads:
        response = api.client.put("/api/v1/settings", json=payload, headers=api.headers)
        assert response.status_code == 422, payload


def test_settings_fallback_when_stored_json_is_corrupt(api) -> None:
    db_execute(
        api.settings,
        "INSERT OR REPLACE INTO app_settings (key, value_json, updated_at) "
        "VALUES ('app_preferences', '{not-json', '2026-01-01T00:00:00+00:00')",
    )
    response = api.client.get("/api/v1/settings", headers=api.headers)
    assert response.status_code == 200
    assert response.json()["theme"] == "system"
    assert response.json()["notifications_enabled"] is True


# --------------------------------------------------------------- dashboard


def test_dashboard_initial_state_is_empty(api) -> None:
    response = api.client.get("/api/v1/dashboard", headers=api.headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["queue"] is None
    assert body["total"] == 0
    assert body["finished"] == 0
    assert body["successful"] == 0
    assert body["success_rate"] is None
    assert body["needs_attention"] == 0
    assert body["pending"] == 0
    assert body["history_total"] == 0
    assert body["events_last_7_days"] == 0
    assert body["last_activity_at"] is None
    assert body["recent_events"] == []
    assert body["counts"]["pending"] == 0


def test_dashboard_aggregates_queue_and_recent_activity(api) -> None:
    add_links(api, f"{PUBLIC_URL}\n{PUBLIC_URL_2}\n{INVITE_URL}\nhttps://t.me/gamma_group")
    rows = db_query(api.settings, "SELECT id FROM queue_items ORDER BY position")
    assert len(rows) == 4
    first, second, third, fourth = (row[0] for row in rows)
    recent = datetime.now(timezone.utc) - timedelta(hours=1)
    first_ts = (recent - timedelta(minutes=15)).isoformat()
    second_ts = (recent - timedelta(minutes=10)).isoformat()
    third_ts = (recent - timedelta(minutes=5)).isoformat()
    db_execute(
        api.settings,
        "UPDATE queue_items SET status = 'joined', processed_at = ?, "
        "community_title = 'Alpha' WHERE id = ?",
        (first_ts, first),
    )
    db_execute(
        api.settings,
        "UPDATE queue_items SET status = 'already_joined', processed_at = ? "
        "WHERE id = ?",
        (second_ts, second),
    )
    db_execute(
        api.settings,
        "UPDATE queue_items SET status = 'failed', error_code = 'join_failed', "
        "error_message = 'Telegram rejected the request.', "
        "processed_at = ? WHERE id = ?",
        (third_ts, third),
    )
    db_execute(
        api.settings,
        "UPDATE queue_items SET status = 'rate_limited', retry_at = '2030-01-01T00:00:00+00:00' "
        "WHERE id = ?",
        (fourth,),
    )

    response = api.client.get("/api/v1/dashboard", headers=api.headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 4
    assert body["pending"] == 0
    assert body["successful"] == 2
    assert body["finished"] == 3
    assert body["needs_attention"] == 2
    assert body["success_rate"] == 67
    assert body["processed_last_7_days"] == 3
    assert body["joined_last_7_days"] == 2
    assert body["history_total"] >= 1
    assert body["events_last_7_days"] >= 1
    assert body["last_activity_at"] is not None
    assert len(body["recent_events"]) >= 1
    assert body["counts"]["joined"] == 1
    assert body["counts"]["already_joined"] == 1


def test_dashboard_recent_window_excludes_old_items(api) -> None:
    add_links(api, PUBLIC_URL)
    db_execute(
        api.settings,
        "UPDATE queue_items SET status = 'joined', "
        "processed_at = '2020-01-01T00:00:00+00:00'",
    )
    body = api.client.get("/api/v1/dashboard", headers=api.headers).json()
    assert body["successful"] == 1
    assert body["processed_last_7_days"] == 0
    assert body["joined_last_7_days"] == 0


# --------------------------------------------------------------- history


def test_history_search_and_event_type_filter(api) -> None:
    add_links(api, PUBLIC_URL)
    # Add synthetic safe activity rows to test filtering across message/type/details.
    db_execute(
        api.settings,
        "INSERT INTO activity_logs (event_type, queue_id, queue_item_id, message, details_json, created_at) "
        "VALUES ('item_joined', NULL, NULL, 'Joined Alpha Group', '{\"community\":\"Alpha\"}', "
        "'2026-01-02T00:00:00+00:00'), "
        "('item_failed', NULL, NULL, 'Could not join 100% Club', NULL, "
        "'2026-01-03T00:00:00+00:00')",
    )

    filtered = api.client.get(
        "/api/v1/history",
        params={"query": "alpha"},
        headers=api.headers,
    )
    assert filtered.status_code == 200, filtered.text
    body = filtered.json()
    assert body["total"] == 1
    assert body["events"][0]["message"] == "Joined Alpha Group"

    by_type = api.client.get(
        "/api/v1/history",
        params={"event_type": "item_failed"},
        headers=api.headers,
    )
    assert by_type.status_code == 200
    assert by_type.json()["total"] == 1
    assert by_type.json()["events"][0]["event_type"] == "item_failed"

    # Wildcard characters in the search term are treated literally.
    literal_percent = api.client.get(
        "/api/v1/history",
        params={"query": "100%"},
        headers=api.headers,
    )
    assert literal_percent.status_code == 200
    assert literal_percent.json()["total"] == 1

    no_match = api.client.get(
        "/api/v1/history",
        params={"query": "alpha", "event_type": "item_failed"},
        headers=api.headers,
    )
    assert no_match.status_code == 200
    assert no_match.json()["total"] == 0

    too_long = api.client.get(
        "/api/v1/history",
        params={"query": "x" * 121},
        headers=api.headers,
    )
    assert too_long.status_code == 422


def test_history_search_newest_first_with_paging(api) -> None:
    add_links(api, PUBLIC_URL)
    db_execute(
        api.settings,
        "INSERT INTO activity_logs (event_type, message, created_at) VALUES "
        "('test_a', 'Needle first', '2026-01-02T00:00:00+00:00'), "
        "('test_a', 'Needle second', '2026-01-03T00:00:00+00:00'), "
        "('test_a', 'Needle third', '2026-01-04T00:00:00+00:00')",
    )
    page = api.client.get(
        "/api/v1/history",
        params={"query": "needle", "limit": 2, "offset": 0},
        headers=api.headers,
    ).json()
    assert page["total"] == 3
    assert [event["message"] for event in page["events"]] == [
        "Needle third",
        "Needle second",
    ]
    next_page = api.client.get(
        "/api/v1/history",
        params={"query": "needle", "limit": 2, "offset": 2},
        headers=api.headers,
    ).json()
    assert [event["message"] for event in next_page["events"]] == ["Needle first"]


# ----------------------------------------------------------------- exports


def test_exports_require_explicit_confirmation(api) -> None:
    add_links(api, PUBLIC_URL)
    history = api.client.post("/api/v1/history/export", json={}, headers=api.headers)
    assert history.status_code == 400
    assert history.json()["detail"]["code"] == "confirmation_required"
    assert "plaintext" in history.json()["detail"]["hint"].lower()

    queue = api.client.post("/api/v1/queue/export", json={}, headers=api.headers)
    assert queue.status_code == 400
    assert queue.json()["detail"]["code"] == "confirmation_required"
    assert "invitation" in queue.json()["detail"]["hint"].lower()

    declined_history = api.client.post(
        "/api/v1/history/export",
        json={"confirmed": False},
        headers=api.headers,
    )
    assert declined_history.status_code == 400
    declined_queue = api.client.post(
        "/api/v1/queue/export",
        json={"confirmed": "yes"},
        headers=api.headers,
    )
    assert declined_queue.status_code == 422


def test_history_csv_export_is_filtered_and_formula_safe(api) -> None:
    add_links(api, f"{PUBLIC_URL}\n{INVITE_URL}")
    db_execute(
        api.settings,
        "INSERT INTO activity_logs (event_type, message, details_json, created_at) VALUES "
        "('item_joined', '=HYPERLINK(\"http://evil\")', NULL, '2026-01-04T00:00:00+00:00'), "
        "('item_failed', 'Safe failure', '{}', '2026-01-05T00:00:00+00:00')",
    )

    response = api.client.post(
        "/api/v1/history/export",
        json={"confirmed": True},
        headers=api.headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["filename"].startswith("telejoin-history-")
    assert body["filename"].endswith(".csv")
    assert body["includes_plaintext_invites"] is False
    assert body["truncated"] is False
    rows = parse_csv(body["content"])
    assert rows[0] == [
        "id",
        "created_at",
        "event_type",
        "queue_id",
        "queue_item_id",
        "message",
        "details",
    ]
    assert body["row_count"] == len(rows) - 1
    messages = [row[5] for row in rows[1:]]
    assert "'=HYPERLINK(\"http://evil\")" in messages
    # Private invitation links never appear in activity history or its export.
    assert "PrivateInvite123" not in body["content"]

    filtered = api.client.post(
        "/api/v1/history/export",
        json={"confirmed": True, "event_type": "item_failed"},
        headers=api.headers,
    )
    assert filtered.status_code == 200
    filtered_body = filtered.json()
    assert filtered_body["row_count"] == 1
    assert "Safe failure" in filtered_body["content"]


def test_queue_csv_export_contains_links_and_plaintext_flag(api) -> None:
    add_links(api, f"{PUBLIC_URL}\n{INVITE_URL}")

    response = api.client.post(
        "/api/v1/queue/export",
        json={"confirmed": True},
        headers=api.headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["filename"].startswith("telejoin-queue-")
    assert body["filename"].endswith(".csv")
    assert body["includes_plaintext_invites"] is True
    assert body["row_count"] == 2
    rows = parse_csv(body["content"])
    assert rows[0][0:4] == ["position", "link_type", "link", "public_username"]
    by_type = {row[1]: row for row in rows[1:]}
    assert by_type["public_username"][2] == PUBLIC_URL
    assert by_type["private_invite"][2] == INVITE_URL


def test_queue_csv_export_empty_queue(api) -> None:
    response = api.client.post(
        "/api/v1/queue/export",
        json={"confirmed": True},
        headers=api.headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["row_count"] == 0
    assert body["includes_plaintext_invites"] is False
    assert len(parse_csv(body["content"])) == 1
