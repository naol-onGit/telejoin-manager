"""Tests for V2 account-scoped queue batches, lifecycle, history, and dashboard."""

from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.security_service import TOKEN_HEADER_NAME

from v2_helpers import (  # noqa: E402
    StubWorker,
    db_execute,
    db_query,
    seed_account,
)

pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Encrypted queue storage uses Windows DPAPI",
)

INVITE_HASH = "WkSeCrEt123456"
INVITE_URL = f"https://t.me/+{INVITE_HASH}"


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
        yield SimpleNamespace(
            client=client,
            settings=settings,
            app=app,
            headers=headers,
        )


def error_code(response) -> str:
    body = response.json()
    assert "detail" in body, body
    return body["detail"]["code"]


def library_add(api, account_id: int, *usernames: str) -> dict[str, Any]:
    text = "\n".join(f"https://t.me/{username}" for username in usernames)
    response = api.client.post(
        f"/api/v1/accounts/{account_id}/links",
        json={"text": text},
        headers=api.headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def link_ids(settings: Settings, account_id: int) -> dict[str, int]:
    rows = db_query(
        settings,
        "SELECT id, public_username FROM collected_links "
        "WHERE account_id = ? AND public_username IS NOT NULL",
        (account_id,),
    )
    return {str(username): int(link_id) for link_id, username in rows}


def set_link_state(
    settings: Settings,
    link_id: int,
    status: str,
    access_requirement: str = "unknown",
) -> None:
    db_execute(
        settings,
        "UPDATE collected_links SET status = ?, access_requirement = ? WHERE id = ?",
        (status, access_requirement, link_id),
    )


def batch_preview(api, account_id: int, ids: list[int]):
    return api.client.post(
        f"/api/v1/accounts/{account_id}/queue/batch/preview",
        json={"link_ids": ids},
        headers=api.headers,
    )


def batch_add(api, account_id: int, ids: list[int]):
    return api.client.post(
        f"/api/v1/accounts/{account_id}/queue/batch",
        json={"link_ids": ids},
        headers=api.headers,
    )


def test_batch_preview_and_add_classifies_outcomes_and_persists_batch_metadata(api) -> None:
    seed_account(api.settings, 1, "alice", connected=True)
    library_add(
        api,
        1,
        "alpha_group",
        "beta_group",
        "gamma_group",
        "delta_group",
        "epsilon_group",
        "zeta_group",
        "eta_group",
        "theta_group",
        "iota_group",
    )
    ids = link_ids(api.settings, 1)
    set_link_state(api.settings, ids["alpha_group"], "active", "direct")
    set_link_state(api.settings, ids["beta_group"], "active", "approval_required")
    # gamma_group stays pending_validation.
    set_link_state(api.settings, ids["delta_group"], "already_member", "direct")
    set_link_state(api.settings, ids["epsilon_group"], "invalid", "direct")
    set_link_state(api.settings, ids["zeta_group"], "expired", "direct")
    set_link_state(api.settings, ids["eta_group"], "failed", "direct")
    set_link_state(api.settings, ids["theta_group"], "active", "direct")
    set_link_state(api.settings, ids["iota_group"], "joined", "direct")

    first = batch_add(api, 1, [ids["theta_group"]])
    assert first.status_code == 200, first.text
    first_body = first.json()
    assert first_body["summary"]["added"] == 1
    assert first_body["summary"]["eligible"] == 1
    first_item = first_body["queue"]["items"][0]
    assert first_item["public_username"] == "theta_group"
    assert first_item["collected_link_id"] == ids["theta_group"]
    assert first_item["batch_number"] == 1
    assert first_item["batch_position"] == 1

    selection = [
        ids["theta_group"],
        ids["alpha_group"],
        ids["alpha_group"],
        ids["beta_group"],
        ids["gamma_group"],
        ids["delta_group"],
        ids["epsilon_group"],
        ids["zeta_group"],
        ids["eta_group"],
        ids["iota_group"],
        999999,
    ]
    preview = batch_preview(api, 1, selection)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert [entry["outcome"] for entry in body["entries"]] == [
        "duplicate_queue",
        "eligible",
        "duplicate_batch",
        "approval_required",
        "needs_validation",
        "already_member",
        "invalid",
        "expired",
        "unavailable",
        "already_queued",
        "missing",
    ]
    assert [entry["link_id"] for entry in body["entries"]] == selection
    assert [entry["eligible"] for entry in body["entries"]] == [
        False,
        True,
        False,
        True,
        False,
        False,
        False,
        False,
        False,
        False,
        False,
    ]
    assert body["summary"] == {
        "total": 11,
        "eligible": 2,
        "added": 0,
        "approval_required": 1,
        "already_member": 1,
        "invalid": 1,
        "expired": 1,
        "unavailable": 1,
        "needs_validation": 1,
        "duplicate_batch": 1,
        "duplicate_queue": 1,
        "missing": 1,
        "already_queued": 1,
    }
    alpha_entry = body["entries"][1]
    assert alpha_entry["display"] == "t.me/alpha_group"
    assert alpha_entry["status"] == "active"
    assert alpha_entry["effective_status"] == "active"
    assert alpha_entry["access_requirement"] == "direct"
    assert alpha_entry["requires_approval"] is False
    assert alpha_entry["needs_validation"] is False
    beta_entry = body["entries"][3]
    assert beta_entry["requires_approval"] is True
    assert beta_entry["needs_validation"] is False
    gamma_entry = body["entries"][4]
    assert gamma_entry["needs_validation"] is True
    assert gamma_entry["requires_approval"] is False
    assert body["entries"][2]["added"] is False
    assert body["entries"][10]["display"] is None
    assert body["entries"][10]["link_type"] is None

    unchanged = api.client.get("/api/v1/accounts/1/queue", headers=api.headers)
    assert unchanged.status_code == 200
    assert unchanged.json()["total"] == 1

    added = batch_add(api, 1, selection)
    assert added.status_code == 200, added.text
    added_body = added.json()
    assert [entry["outcome"] for entry in added_body["entries"]] == [
        entry["outcome"] for entry in body["entries"]
    ]
    assert [entry["added"] for entry in added_body["entries"]] == [
        False,
        True,
        False,
        True,
        False,
        False,
        False,
        False,
        False,
        False,
        False,
    ]
    assert added_body["summary"] == {
        "total": 11,
        "eligible": 2,
        "added": 2,
        "approval_required": 1,
        "already_member": 1,
        "invalid": 1,
        "expired": 1,
        "unavailable": 1,
        "needs_validation": 1,
        "duplicate_batch": 1,
        "duplicate_queue": 1,
        "missing": 1,
        "already_queued": 1,
    }

    state = added_body["queue"]
    assert state["queue"]["account_id"] == 1
    assert state["queue"]["status"] == "idle"
    assert state["total"] == 3
    assert state["counts"]["pending"] == 3
    items = state["items"]
    assert [item["public_username"] for item in items] == [
        "theta_group",
        "alpha_group",
        "beta_group",
    ]
    assert [item["collected_link_id"] for item in items] == [
        ids["theta_group"],
        ids["alpha_group"],
        ids["beta_group"],
    ]
    assert [item["batch_number"] for item in items] == [1, 2, 2]
    assert [item["batch_position"] for item in items] == [1, 1, 2]
    assert [item["normalized_url"] for item in items] == [
        "https://t.me/theta_group",
        "https://t.me/alpha_group",
        "https://t.me/beta_group",
    ]

    queue_rows = db_query(
        api.settings,
        "SELECT account_id, status FROM queues",
    )
    assert queue_rows == [(1, "idle")]
    history = api.client.get("/api/v1/accounts/1/history", headers=api.headers).json()
    batch_events = [
        event
        for event in history["events"]
        if event["event_type"] == "links_added"
        and event["details"]
        and "batch_number" in event["details"]
    ]
    assert len(batch_events) == 2
    latest = batch_events[0]
    assert latest["account_id"] == 1
    assert latest["details"]["batch_number"] == 2
    assert latest["details"]["added"] == 2
    assert latest["details"]["approval_required"] == 1
    assert latest["details"]["duplicate_batch"] == 1
    assert latest["details"]["duplicate_queue"] == 1
    assert latest["details"]["missing"] == 1
    assert latest["details"]["item_ids"] == [item["id"] for item in items[1:]]
    assert latest["details"]["link_ids"] == [ids["alpha_group"], ids["beta_group"]]


def test_batch_add_private_link_keeps_invite_encrypted_and_masked(api) -> None:
    seed_account(api.settings, 1, "alice", connected=True)
    added = api.client.post(
        "/api/v1/accounts/1/links",
        json={"text": INVITE_URL},
        headers=api.headers,
    )
    assert added.status_code == 200, added.text
    private_id = int(db_query(api.settings, "SELECT id FROM collected_links")[0][0])
    set_link_state(api.settings, private_id, "active", "direct")

    response = batch_add(api, 1, [private_id])
    assert response.status_code == 200, response.text
    assert INVITE_HASH not in response.text
    body = response.json()
    assert body["summary"]["added"] == 1
    assert body["entries"][0]["display"] == "t.me/+••••3456"
    item = body["queue"]["items"][0]
    assert item["link_type"] == "private_invite"
    assert item["display"] == "t.me/+••••3456"
    assert item["public_username"] is None
    assert item["normalized_url"] is None
    assert item["collected_link_id"] == private_id
    assert item["batch_number"] == 1
    assert item["batch_position"] == 1
    stored = db_query(
        api.settings,
        "SELECT invite_url_encrypted FROM queue_items WHERE id = ?",
        (item["id"],),
    )[0][0]
    assert stored and INVITE_HASH not in stored

    state = api.client.get("/api/v1/accounts/1/queue", headers=api.headers)
    assert state.status_code == 200
    assert INVITE_HASH not in state.text

    exported = api.client.post(
        "/api/v1/accounts/1/queue/export",
        json={"confirmed": True},
        headers=api.headers,
    )
    assert exported.status_code == 200, exported.text
    export_body = exported.json()
    assert export_body["includes_plaintext_invites"] is True
    assert f"https://t.me/+{INVITE_HASH}" in export_body["content"]


def test_account_ownership_isolation_and_legacy_read_only_guards(api) -> None:
    seed_account(api.settings, 1, "alice", connected=True)
    seed_account(api.settings, 2, "bob", connected=True)
    seed_account(api.settings, 3, "legacy", kind="legacy_v1")
    seed_account(api.settings, 4, "removed", removed=True)
    library_add(api, 1, "alpha_group")
    library_add(api, 2, "beta_group")
    ids_one = link_ids(api.settings, 1)
    ids_two = link_ids(api.settings, 2)
    alpha_id = ids_one["alpha_group"]
    beta_id = ids_two["beta_group"]
    set_link_state(api.settings, alpha_id, "active", "direct")
    set_link_state(api.settings, beta_id, "active", "direct")

    cross_preview = batch_preview(api, 2, [alpha_id])
    assert cross_preview.status_code == 200, cross_preview.text
    assert cross_preview.json()["entries"][0]["outcome"] == "missing"
    assert cross_preview.json()["summary"]["missing"] == 1

    cross_add = batch_add(api, 2, [alpha_id])
    assert cross_add.status_code == 200, cross_add.text
    assert cross_add.json()["summary"]["added"] == 0
    assert cross_add.json()["summary"]["missing"] == 1
    empty_two = api.client.get("/api/v1/accounts/2/queue", headers=api.headers)
    assert empty_two.status_code == 200
    assert empty_two.json()["queue"] is None

    added_one = batch_add(api, 1, [alpha_id])
    assert added_one.status_code == 200, added_one.text
    added_two = batch_add(api, 2, [beta_id])
    assert added_two.status_code == 200, added_two.text
    item_one_id = added_one.json()["queue"]["items"][0]["id"]

    queue_one = api.client.get("/api/v1/accounts/1/queue", headers=api.headers).json()
    queue_two = api.client.get("/api/v1/accounts/2/queue", headers=api.headers).json()
    assert queue_one["queue"]["account_id"] == 1
    assert [item["public_username"] for item in queue_one["items"]] == ["alpha_group"]
    assert queue_two["queue"]["account_id"] == 2
    assert [item["public_username"] for item in queue_two["items"]] == ["beta_group"]
    v1_queue = api.client.get("/api/v1/queue", headers=api.headers).json()
    assert v1_queue["queue"]["account_id"] == 1
    assert [item["public_username"] for item in v1_queue["items"]] == ["alpha_group"]

    legacy_queue = api.client.get("/api/v1/accounts/3/queue", headers=api.headers)
    assert legacy_queue.status_code == 200
    assert legacy_queue.json()["queue"] is None
    legacy_history = api.client.get("/api/v1/accounts/3/history", headers=api.headers)
    assert legacy_history.status_code == 200
    legacy_dashboard = api.client.get("/api/v1/accounts/3/dashboard", headers=api.headers)
    assert legacy_dashboard.status_code == 200
    assert legacy_dashboard.json()["total"] == 0
    legacy_links = api.client.get("/api/v1/accounts/3/links", headers=api.headers)
    assert legacy_links.status_code == 200
    assert legacy_links.json()["total"] == 0
    legacy_preview = batch_preview(api, 3, [alpha_id])
    assert legacy_preview.status_code == 200
    assert legacy_preview.json()["entries"][0]["outcome"] == "missing"

    legacy_mutations = [
        batch_add(api, 3, [alpha_id]),
        api.client.post(
            "/api/v1/accounts/3/queue/start",
            json={"confirmed": True},
            headers=api.headers,
        ),
        api.client.post("/api/v1/accounts/3/queue/pause", headers=api.headers),
        api.client.post("/api/v1/accounts/3/queue/stop", headers=api.headers),
        api.client.post(
            "/api/v1/accounts/3/queue/clear-completed",
            headers=api.headers,
        ),
        api.client.delete(
            f"/api/v1/accounts/3/queue/items/{item_one_id}",
            headers=api.headers,
        ),
        api.client.post(
            f"/api/v1/accounts/3/queue/items/{item_one_id}/retry",
            headers=api.headers,
        ),
    ]
    for response in legacy_mutations:
        assert response.status_code == 409, response.text
        assert error_code(response) == "legacy_account_read_only"

    for path in (
        "/api/v1/accounts/999/queue",
        "/api/v1/accounts/999/links",
        "/api/v1/accounts/999/history",
        "/api/v1/accounts/999/dashboard",
        "/api/v1/accounts/4/queue",
        "/api/v1/accounts/4/links",
    ):
        response = api.client.get(path, headers=api.headers)
        assert response.status_code == 404, (path, response.text)
        assert error_code(response) == "account_not_found"
    removed_batch = batch_add(api, 4, [alpha_id])
    assert removed_batch.status_code == 404
    assert error_code(removed_batch) == "account_not_found"

    cross_retry = api.client.post(
        f"/api/v1/accounts/2/queue/items/{item_one_id}/retry",
        headers=api.headers,
    )
    assert cross_retry.status_code == 404
    assert error_code(cross_retry) == "item_not_found"
    cross_remove = api.client.delete(
        f"/api/v1/accounts/2/queue/items/{item_one_id}",
        headers=api.headers,
    )
    assert cross_remove.status_code == 404
    assert error_code(cross_remove) == "item_not_found"
    still_pending = api.client.get("/api/v1/accounts/1/queue", headers=api.headers).json()
    assert still_pending["items"][0]["status"] == "pending"


def test_scoped_lifecycle_dashboard_and_exports_do_not_leak_between_accounts(api) -> None:
    seed_account(api.settings, 1, "alice", connected=True)
    seed_account(api.settings, 2, "bob", connected=True)
    library_add(api, 1, "alpha_group")
    library_add(api, 2, "beta_group")
    alpha_id = link_ids(api.settings, 1)["alpha_group"]
    beta_id = link_ids(api.settings, 2)["beta_group"]
    set_link_state(api.settings, alpha_id, "active", "direct")
    set_link_state(api.settings, beta_id, "active", "direct")
    added_one = batch_add(api, 1, [alpha_id])
    added_two = batch_add(api, 2, [beta_id])
    assert added_one.status_code == 200
    assert added_two.status_code == 200
    item_one_id = added_one.json()["queue"]["items"][0]["id"]
    item_two_id = added_two.json()["queue"]["items"][0]["id"]

    started = api.client.post(
        "/api/v1/accounts/1/queue/start",
        json={"confirmed": True},
        headers=api.headers,
    )
    assert started.status_code == 200, started.text
    assert started.json()["queue"]["status"] == "running"
    queue_two = api.client.get("/api/v1/accounts/2/queue", headers=api.headers).json()
    assert queue_two["queue"]["status"] == "idle"

    invalid_pause = api.client.post(
        "/api/v1/accounts/2/queue/pause",
        headers=api.headers,
    )
    assert invalid_pause.status_code == 409
    assert error_code(invalid_pause) == "invalid_transition"

    paused = api.client.post("/api/v1/accounts/1/queue/pause", headers=api.headers)
    assert paused.status_code == 200
    assert paused.json()["queue"]["status"] == "paused"
    resumed = api.client.post("/api/v1/accounts/1/queue/resume", headers=api.headers)
    assert resumed.status_code == 200
    assert resumed.json()["queue"]["status"] == "running"

    db_execute(
        api.settings,
        "UPDATE queue_items SET status = 'failed', error_code = 'network_error', "
        "error_message = 'Could not reach Telegram.' WHERE id = ?",
        (item_one_id,),
    )
    retried = api.client.post(
        f"/api/v1/accounts/1/queue/items/{item_one_id}/retry",
        headers=api.headers,
    )
    assert retried.status_code == 200, retried.text
    assert retried.json()["items"][0]["status"] == "pending"
    untouched = api.client.get("/api/v1/accounts/2/queue", headers=api.headers).json()
    assert untouched["items"][0]["id"] == item_two_id
    assert untouched["items"][0]["status"] == "pending"
    assert untouched["queue"]["status"] == "idle"

    stopped = api.client.post("/api/v1/accounts/1/queue/stop", headers=api.headers)
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["queue"]["status"] == "stopped"
    still_two = api.client.get("/api/v1/accounts/2/queue", headers=api.headers).json()
    assert still_two["queue"]["status"] == "idle"

    history_one = api.client.get("/api/v1/accounts/1/history", headers=api.headers).json()
    history_two = api.client.get("/api/v1/accounts/2/history", headers=api.headers).json()
    assert history_one["events"]
    assert history_two["events"]
    assert all(event["account_id"] == 1 for event in history_one["events"])
    assert all(event["account_id"] == 2 for event in history_two["events"])
    assert any(event["event_type"] == "queue_started" for event in history_one["events"])
    assert all(event["event_type"] != "queue_started" for event in history_two["events"])
    assert "beta_group" not in str(history_one)
    assert "alpha_group" not in str(history_two)
    v1_history = api.client.get("/api/v1/history", headers=api.headers).json()
    assert v1_history["total"] == history_one["total"]
    assert v1_history["events"] == history_one["events"]

    dashboard_one = api.client.get("/api/v1/accounts/1/dashboard", headers=api.headers)
    assert dashboard_one.status_code == 200, dashboard_one.text
    dashboard_two = api.client.get("/api/v1/accounts/2/dashboard", headers=api.headers)
    assert dashboard_two.status_code == 200, dashboard_two.text
    body_one = dashboard_one.json()
    body_two = dashboard_two.json()
    assert body_one["queue"]["account_id"] == 1
    assert body_two["queue"]["account_id"] == 2
    assert body_one["total"] == 1
    assert body_two["total"] == 1
    assert body_one["history_total"] == history_one["total"]
    assert body_two["history_total"] == history_two["total"]
    assert all(event["account_id"] == 1 for event in body_one["recent_events"])
    assert all(event["account_id"] == 2 for event in body_two["recent_events"])
    v1_dashboard = api.client.get("/api/v1/dashboard", headers=api.headers).json()
    assert v1_dashboard == body_one

    unconfirmed_queue = api.client.post(
        "/api/v1/accounts/1/queue/export",
        json={"confirmed": False},
        headers=api.headers,
    )
    assert unconfirmed_queue.status_code == 400
    assert error_code(unconfirmed_queue) == "confirmation_required"
    unconfirmed_history = api.client.post(
        "/api/v1/accounts/1/history/export",
        json={"confirmed": False},
        headers=api.headers,
    )
    assert unconfirmed_history.status_code == 400
    assert error_code(unconfirmed_history) == "confirmation_required"

    export_one = api.client.post(
        "/api/v1/accounts/1/queue/export",
        json={"confirmed": True},
        headers=api.headers,
    )
    assert export_one.status_code == 200, export_one.text
    exported_one = export_one.json()
    assert exported_one["row_count"] == 1
    assert exported_one["includes_plaintext_invites"] is False
    assert "https://t.me/alpha_group" in exported_one["content"]
    assert "beta_group" not in exported_one["content"]

    export_two = api.client.post(
        "/api/v1/accounts/2/queue/export",
        json={"confirmed": True},
        headers=api.headers,
    )
    assert export_two.status_code == 200, export_two.text
    assert "https://t.me/beta_group" in export_two.json()["content"]
    assert "alpha_group" not in export_two.json()["content"]

    export_history_one = api.client.post(
        "/api/v1/accounts/1/history/export",
        json={"confirmed": True},
        headers=api.headers,
    )
    assert export_history_one.status_code == 200, export_history_one.text
    assert export_history_one.json()["row_count"] == history_one["total"]
    assert "beta_group" not in export_history_one.json()["content"]
    export_history_two = api.client.post(
        "/api/v1/accounts/2/history/export",
        json={"confirmed": True},
        headers=api.headers,
    )
    assert export_history_two.status_code == 200, export_history_two.text
    assert export_history_two.json()["row_count"] == history_two["total"]
    assert "alpha_group" not in export_history_two.json()["content"]


def test_v1_routes_keep_unscoped_queue_until_primary_has_queue_and_check_primary_auth(
    api,
) -> None:
    added = api.client.post(
        "/api/v1/queue/links",
        json={"text": "https://t.me/alpha_group"},
        headers=api.headers,
    )
    assert added.status_code == 200, added.text
    added_body = added.json()
    assert added_body["summary"]["added"] == 1
    assert added_body["queue"]["queue"]["account_id"] is None
    assert db_query(api.settings, "SELECT account_id FROM queues") == [(None,)]
    assert db_query(
        api.settings,
        "SELECT DISTINCT account_id FROM activity_logs",
    ) == [(None,)]
    v1_queue = api.client.get("/api/v1/queue", headers=api.headers).json()
    assert v1_queue["queue"]["account_id"] is None
    assert [item["public_username"] for item in v1_queue["items"]] == ["alpha_group"]
    v1_dashboard = api.client.get("/api/v1/dashboard", headers=api.headers).json()
    assert v1_dashboard["queue"]["account_id"] is None
    assert v1_dashboard["total"] == 1
    assert v1_dashboard["history_total"] == 1

    # A real primary account created after V1 unscoped data exists keeps using
    # that unscoped queue until the primary has its own queue.
    seed_account(api.settings, 1, "alice", connected=False)
    still_unscoped = api.client.get("/api/v1/queue", headers=api.headers).json()
    assert still_unscoped["queue"]["account_id"] is None
    assert still_unscoped["total"] == 1
    post_account = api.client.post(
        "/api/v1/queue/links",
        json={"text": "https://t.me/beta_group"},
        headers=api.headers,
    )
    assert post_account.status_code == 200, post_account.text
    assert post_account.json()["queue"]["queue"]["account_id"] is None
    assert post_account.json()["queue"]["total"] == 2

    library = api.client.post(
        "/api/v1/accounts/1/links",
        json={"text": "https://t.me/beta_group"},
        headers=api.headers,
    )
    assert library.status_code == 200, library.text
    beta_library_id = link_ids(api.settings, 1)["beta_group"]
    set_link_state(api.settings, beta_library_id, "active", "direct")
    account_queue = batch_add(api, 1, [beta_library_id])
    assert account_queue.status_code == 200, account_queue.text
    assert account_queue.json()["queue"]["queue"]["account_id"] == 1

    resolved_queue = api.client.get("/api/v1/queue", headers=api.headers).json()
    assert resolved_queue["queue"]["account_id"] == 1
    assert resolved_queue["total"] == 1
    assert [item["public_username"] for item in resolved_queue["items"]] == ["beta_group"]
    resolved_history = api.client.get("/api/v1/history", headers=api.headers).json()
    assert resolved_history["events"]
    assert all(event["account_id"] == 1 for event in resolved_history["events"])
    resolved_dashboard = api.client.get("/api/v1/dashboard", headers=api.headers).json()
    assert resolved_dashboard["queue"]["account_id"] == 1
    assert resolved_dashboard["total"] == 1
    assert resolved_dashboard["history_total"] == resolved_history["total"]

    # V1 start checks the resolved primary account, not any other account.
    seed_account(api.settings, 2, "bob", connected=True)
    blocked = api.client.post(
        "/api/v1/queue/start",
        json={"confirmed": True},
        headers=api.headers,
    )
    assert blocked.status_code == 409
    assert error_code(blocked) == "telegram_not_connected"
    assert api.client.get("/api/v1/queue", headers=api.headers).json()["queue"]["status"] == "idle"

    seed_account(api.settings, 1, "alice", connected=True, session_string="SESSION-ALICE")
    started = api.client.post(
        "/api/v1/queue/start",
        json={"confirmed": True},
        headers=api.headers,
    )
    assert started.status_code == 200, started.text
    assert started.json()["queue"]["account_id"] == 1
    assert started.json()["queue"]["status"] == "running"


def test_v1_routes_read_legacy_account_read_only_and_prefer_new_real_primary(api) -> None:
    seed_account(api.settings, 1, "alice", connected=False)
    added = api.client.post(
        "/api/v1/queue/links",
        json={"text": "https://t.me/alpha_group"},
        headers=api.headers,
    )
    assert added.status_code == 200, added.text
    assert added.json()["queue"]["queue"]["account_id"] == 1
    db_execute(
        api.settings,
        "UPDATE telegram_account SET account_kind = 'legacy_v1', username = NULL, "
        "telegram_user_id = NULL, is_authorized = 0, connection_status = 'disconnected', "
        "session_file = NULL WHERE id = 1",
    )

    legacy_queue = api.client.get("/api/v1/queue", headers=api.headers)
    assert legacy_queue.status_code == 200, legacy_queue.text
    assert legacy_queue.json()["queue"]["account_id"] == 1
    assert legacy_queue.json()["total"] == 1
    legacy_history = api.client.get("/api/v1/history", headers=api.headers).json()
    assert legacy_history["events"]
    assert all(event["account_id"] == 1 for event in legacy_history["events"])
    legacy_dashboard = api.client.get("/api/v1/dashboard", headers=api.headers).json()
    assert legacy_dashboard["queue"]["account_id"] == 1
    assert legacy_dashboard["total"] == 1
    assert legacy_dashboard["history_total"] == legacy_history["total"]

    blocked = api.client.post(
        "/api/v1/queue/links",
        json={"text": "https://t.me/beta_group"},
        headers=api.headers,
    )
    assert blocked.status_code == 409
    assert error_code(blocked) == "legacy_account_read_only"
    blocked_start = api.client.post(
        "/api/v1/queue/start",
        json={"confirmed": True},
        headers=api.headers,
    )
    assert blocked_start.status_code == 409
    assert error_code(blocked_start) == "legacy_account_read_only"

    # Once a real Telegram account exists it becomes the V1 primary even while
    # the legacy account still retains its migrated queue.
    seed_account(api.settings, 2, "bob", connected=False)
    empty_primary = api.client.get("/api/v1/queue", headers=api.headers).json()
    assert empty_primary["queue"] is None
    created_primary = api.client.post(
        "/api/v1/queue/links",
        json={"text": "https://t.me/gamma_group"},
        headers=api.headers,
    )
    assert created_primary.status_code == 200, created_primary.text
    assert created_primary.json()["queue"]["queue"]["account_id"] == 2
    assert created_primary.json()["queue"]["items"][0]["public_username"] == "gamma_group"
    assert db_query(
        api.settings,
        "SELECT DISTINCT account_id FROM queues ORDER BY account_id",
    ) == [(1,), (2,)]
