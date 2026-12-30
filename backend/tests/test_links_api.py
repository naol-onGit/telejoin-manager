"""Tests for V2 account-scoped collected links, validation, and copy."""

from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from telethon import errors, types
from telethon.tl.functions.channels import GetParticipantRequest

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
    reason="Encrypted link storage uses Windows DPAPI",
)

INVITE_HASH = "AbCdEf123456"
INVITE_URL = f"https://t.me/+{INVITE_HASH}"
PUBLIC_URL = "https://t.me/Alpha_Group"
PUBLIC_DISPLAY = "t.me/alpha_group"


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


class FakeTelegramWorld:
    def __init__(self) -> None:
        self.entities: dict[str, Any] = {}
        self.entity_errors: dict[str, BaseException] = {}
        self.members: set[int] = set()
        self.invite_checks: dict[str, Any] = {}
        self.clients: list[FakeTelegramClient] = []

    def factory(self, session_string: str, api_id: int, api_hash: str) -> FakeTelegramClient:
        client = FakeTelegramClient(self, session_string, api_id, api_hash)
        self.clients.append(client)
        return client


class FakeTelegramClient:
    def __init__(
        self,
        world: FakeTelegramWorld,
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

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False
        self.disconnected = True

    async def get_me(self) -> Any:
        return SimpleNamespace(id=1, username="alice")

    async def get_entity(self, peer: str) -> Any:
        cleaned = str(peer).lstrip("@").lower()
        error = self.world.entity_errors.get(cleaned)
        if error is not None:
            raise error
        if cleaned in self.world.entities:
            return self.world.entities[cleaned]
        raise ValueError("unknown username")

    async def __call__(self, request: Any) -> Any:
        if isinstance(request, GetParticipantRequest):
            channel_id = int(request.channel.id)
            if channel_id in self.world.members:
                return SimpleNamespace(participant=SimpleNamespace(user_id=1))
            raise errors.UserNotParticipantError(request=None)
        if type(request).__name__ == "CheckChatInviteRequest":
            handler = self.world.invite_checks.get(request.hash)
            if isinstance(handler, BaseException):
                raise handler
            if handler is None:
                raise errors.InviteHashInvalidError(request=None)
            return handler
        raise AssertionError(f"Unexpected request: {type(request).__name__}")


def make_channel(
    channel_id: int,
    username: str,
    title: str,
    *,
    join_request: bool = False,
) -> types.Channel:
    return types.Channel(
        id=channel_id,
        title=title,
        photo=types.ChatPhotoEmpty(),
        date=None,
        username=username,
        megagroup=True,
        access_hash=1000 + channel_id,
        join_request=join_request,
    )


def make_invite(title: str, *, request_needed: bool = True) -> types.ChatInvite:
    return types.ChatInvite(
        title=title,
        photo=types.ChatPhotoEmpty(),
        participants_count=10,
        color=0,
        channel=True,
        megagroup=True,
        request_needed=request_needed,
    )


def add_links(source: Any, account_id: int, text: str, headers: dict[str, str] | None = None):
    if hasattr(source, "client"):
        client, resolved_headers = source.client, source.headers
    else:
        client, resolved_headers = source, headers
    assert resolved_headers is not None
    return client.post(
        f"/api/v1/accounts/{account_id}/links",
        json={"text": text},
        headers=resolved_headers,
    )


def link_id_for(source: Any, account_id: int, username: str) -> int:
    settings = source.settings if hasattr(source, "settings") else source
    rows = db_query(
        settings,
        "SELECT id FROM collected_links WHERE account_id = ? AND public_username = ?",
        (account_id, username),
    )
    assert len(rows) == 1
    return int(rows[0][0])


def test_link_endpoints_require_token(api) -> None:
    requests = [
        ("get", "/api/v1/accounts/1/links", None),
        ("post", "/api/v1/accounts/1/links/extract", {"text": PUBLIC_URL}),
        ("post", "/api/v1/accounts/1/links", {"text": PUBLIC_URL}),
        ("get", "/api/v1/accounts/1/links/1", None),
        ("post", "/api/v1/accounts/1/links/1/validate", None),
        ("put", "/api/v1/accounts/1/links/1/override", {"status": "active"}),
        ("delete", "/api/v1/accounts/1/links/1", None),
        ("post", "/api/v1/accounts/1/links/1/copy", None),
    ]
    for method, path, payload in requests:
        kwargs = {"json": payload} if payload is not None else {}
        response = getattr(api.client, method)(path, **kwargs)
        assert response.status_code == 401, (method, path, response.text)


def test_extract_add_mask_dedupe_and_list_links(api) -> None:
    seed_account(api.settings, 1, "alice", connected=False)
    message = (
        f"Join {PUBLIC_URL} or {INVITE_URL} today! "
        f"Duplicate {PUBLIC_URL.replace('Alpha_Group', 'alpha_group')} "
        "and invalid https://t.me/x plus https://example.com/ignored"
    )

    preview = api.client.post(
        "/api/v1/accounts/1/links/extract",
        json={"text": message},
        headers=api.headers,
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert [entry["status"] for entry in body["entries"]] == [
        "ready",
        "ready",
        "duplicate_batch",
        "invalid",
    ]
    assert body["summary"] == {
        "total": 4,
        "ready": 2,
        "duplicate_library": 0,
        "duplicate_batch": 1,
        "invalid": 1,
    }
    assert body["entries"][0]["display"] == PUBLIC_DISPLAY
    assert body["entries"][1]["display"] == "t.me/+••••3456"
    assert INVITE_HASH not in preview.text
    assert db_query(api.settings, "SELECT COUNT(*) FROM collected_links")[0][0] == 0

    added = add_links(api, 1, message)
    assert added.status_code == 200, added.text
    added_body = added.json()
    assert [entry["status"] for entry in added_body["entries"]] == [
        "added",
        "added",
        "duplicate_batch",
        "invalid",
    ]
    assert added_body["summary"] == {
        "total": 4,
        "added": 2,
        "duplicate_library": 0,
        "duplicate_batch": 1,
        "invalid": 1,
    }
    assert added_body["entries"][0]["link_id"] is not None
    assert added_body["entries"][1]["link_id"] is not None
    assert INVITE_HASH not in added.text

    rows = db_query(
        api.settings,
        "SELECT link_type, public_username, normalized_url, original_url, "
        "invite_url_encrypted, fingerprint, account_id, status, access_requirement "
        "FROM collected_links ORDER BY id",
    )
    assert len(rows) == 2
    public_row, private_row = rows
    assert public_row[0] == "public_username"
    assert public_row[1] == "alpha_group"
    assert public_row[2] == "https://t.me/alpha_group"
    assert public_row[3] == PUBLIC_URL
    assert public_row[4] is None
    assert len(public_row[5]) == 64
    assert public_row[6] == 1
    assert public_row[7] == "pending_validation"
    assert public_row[8] == "unknown"
    assert private_row[0] == "private_invite"
    assert private_row[1] is None
    assert private_row[2] is None
    assert private_row[3] is None
    assert private_row[4]
    assert INVITE_HASH not in private_row[4]
    assert private_row[6] == 1

    listed = api.client.get("/api/v1/accounts/1/links", headers=api.headers)
    assert listed.status_code == 200, listed.text
    list_body = listed.json()
    assert list_body["total"] == 2
    assert list_body["counts"]["pending_validation"] == 2
    assert INVITE_HASH not in listed.text
    public_record = next(
        link for link in list_body["links"] if link["public_username"] == "alpha_group"
    )
    private_record = next(
        link for link in list_body["links"] if link["link_type"] == "private_invite"
    )
    assert public_record["display"] == PUBLIC_DISPLAY
    assert public_record["normalized_url"] == "https://t.me/alpha_group"
    assert private_record["display"] == "t.me/+••••3456"
    assert private_record["public_username"] is None
    assert private_record["normalized_url"] is None
    assert private_record["original_url"] is None

    again = add_links(api, 1, f"{PUBLIC_URL}\n{INVITE_URL}")
    assert again.status_code == 200, again.text
    assert [entry["status"] for entry in again.json()["entries"]] == [
        "duplicate_library",
        "duplicate_library",
    ]
    assert again.json()["summary"] == {
        "total": 2,
        "added": 0,
        "duplicate_library": 2,
        "duplicate_batch": 0,
        "invalid": 0,
    }
    assert db_query(api.settings, "SELECT COUNT(*) FROM collected_links")[0][0] == 2

    history = api.client.get("/api/v1/accounts/1/history", headers=api.headers).json()
    added_events = [event for event in history["events"] if event["event_type"] == "links_added"]
    assert len(added_events) == 1
    assert added_events[0]["account_id"] == 1
    assert added_events[0]["details"]["added"] == 2


def test_copy_resolves_plaintext_only_for_owner_and_masks_private_links(api) -> None:
    seed_account(api.settings, 1, "alice", connected=False)
    seed_account(api.settings, 2, "bob", connected=False)
    assert add_links(api, 1, f"{PUBLIC_URL}\n{INVITE_URL}").status_code == 200

    public_id = link_id_for(api, 1, "alpha_group")
    private_rows = db_query(
        api.settings,
        "SELECT id FROM collected_links WHERE account_id = 1 AND link_type = 'private_invite'",
    )
    private_id = int(private_rows[0][0])

    public_copy = api.client.post(
        f"/api/v1/accounts/1/links/{public_id}/copy",
        headers=api.headers,
    )
    assert public_copy.status_code == 200, public_copy.text
    assert public_copy.json() == {
        "link_id": public_id,
        "link_type": "public_username",
        "url": PUBLIC_URL,
    }

    private_copy = api.client.post(
        f"/api/v1/accounts/1/links/{private_id}/copy",
        headers=api.headers,
    )
    assert private_copy.status_code == 200, private_copy.text
    assert private_copy.json() == {
        "link_id": private_id,
        "link_type": "private_invite",
        "url": f"https://t.me/+{INVITE_HASH}",
    }

    for link_id in (public_id, private_id):
        for method, suffix in (
            ("get", ""),
            ("post", "/copy"),
            ("put", "/override"),
            ("delete", ""),
        ):
            kwargs = {"json": {"status": "active"}} if suffix == "/override" else {}
            response = getattr(api.client, method)(
                f"/api/v1/accounts/2/links/{link_id}{suffix}",
                headers=api.headers,
                **kwargs,
            )
            assert response.status_code == 404, (method, suffix, response.text)
            assert response.json()["detail"]["code"] == "link_not_found"

    assert api.client.get("/api/v1/accounts/2/links", headers=api.headers).json()["total"] == 0
    assert api.client.get("/api/v1/accounts/2/links", headers=api.headers).json()["links"] == []
    missing_account = api.client.get("/api/v1/accounts/999/links", headers=api.headers)
    assert missing_account.status_code == 404
    assert missing_account.json()["detail"]["code"] == "account_not_found"


def test_validate_public_and_private_links_uses_owning_account_client(
    make_settings,
    token,
) -> None:
    settings: Settings = make_settings()
    world = FakeTelegramWorld()
    alpha = make_channel(101, "alpha_group", "Alpha Group")
    beta = make_channel(102, "beta_group", "Beta Group")
    approval = make_channel(103, "approval_group", "Approval Group", join_request=True)
    world.entities.update(
        {
            "alpha_group": alpha,
            "beta_group": beta,
            "approval_group": approval,
        }
    )
    world.members.add(102)
    world.invite_checks[INVITE_HASH] = make_invite("Private Approval", request_needed=True)

    app = create_app(
        settings,
        telegram_client_factory=world.factory,
        queue_worker_factory=lambda _queue, _auth: StubWorker(),
    )
    headers = {TOKEN_HEADER_NAME: token}
    with TestClient(app, base_url="http://127.0.0.1") as client:
        seed_account(settings, 1, "alice", connected=True, session_string="SESSION-ALICE")
        seed_account(settings, 2, "bob", connected=True, session_string="SESSION-BOB")
        assert add_links(
            client,
            1,
            f"{PUBLIC_URL}\n{INVITE_URL}\nhttps://t.me/approval_group",
            headers,
        ).status_code == 200
        assert add_links(client, 2, "https://t.me/beta_group", headers).status_code == 200

        public_id = link_id_for(settings, 1, "alpha_group")
        private_id = int(
            db_query(
                settings,
                "SELECT id FROM collected_links WHERE account_id = 1 "
                "AND link_type = 'private_invite'",
            )[0][0]
        )
        approval_id = link_id_for(settings, 1, "approval_group")
        beta_id = link_id_for(settings, 2, "beta_group")

        active = client.post(
            f"/api/v1/accounts/1/links/{public_id}/validate",
            headers=headers,
        )
        assert active.status_code == 200, active.text
        active_link = active.json()["link"]
        assert active_link["status"] == "active"
        assert active_link["effective_status"] == "active"
        assert active_link["access_requirement"] == "direct"
        assert active_link["community_id"] == 101
        assert active_link["community_name"] == "Alpha Group"
        assert active_link["community_username"] == "alpha_group"
        assert active_link["validation_evidence_code"] == "active"
        assert active_link["last_validated_at"] is not None
        assert world.clients[-1].session_string == "SESSION-ALICE"
        assert world.clients[-1].disconnected is True

        approval_result = client.post(
            f"/api/v1/accounts/1/links/{approval_id}/validate",
            headers=headers,
        )
        assert approval_result.status_code == 200, approval_result.text
        approval_link = approval_result.json()["link"]
        assert approval_link["status"] == "active"
        assert approval_link["access_requirement"] == "approval_required"
        assert approval_link["validation_evidence_code"] == "approval_required"
        assert world.clients[-1].session_string == "SESSION-ALICE"

        private_result = client.post(
            f"/api/v1/accounts/1/links/{private_id}/validate",
            headers=headers,
        )
        assert private_result.status_code == 200, private_result.text
        private_link = private_result.json()["link"]
        assert private_link["status"] == "active"
        assert private_link["access_requirement"] == "approval_required"
        assert private_link["community_name"] == "Private Approval"
        assert private_link["validation_evidence_code"] == "approval_required"
        assert INVITE_HASH not in private_result.text
        assert world.clients[-1].session_string == "SESSION-ALICE"

        already = client.post(
            f"/api/v1/accounts/2/links/{beta_id}/validate",
            headers=headers,
        )
        assert already.status_code == 200, already.text
        beta_link = already.json()["link"]
        assert beta_link["status"] == "already_member"
        assert beta_link["access_requirement"] == "direct"
        assert beta_link["community_id"] == 102
        assert beta_link["validation_evidence_code"] == "already_member"
        assert world.clients[-1].session_string == "SESSION-BOB"
        assert world.clients[-1].disconnected is True

        history_one = client.get("/api/v1/accounts/1/history", headers=headers).json()
        validated_one = [
            event for event in history_one["events"] if event["event_type"] == "link_validated"
        ]
        assert len(validated_one) == 3
        assert all(event["account_id"] == 1 for event in validated_one)
        assert INVITE_HASH not in history_one_text(history_one)

        history_two = client.get("/api/v1/accounts/2/history", headers=headers).json()
        validated_two = [
            event for event in history_two["events"] if event["event_type"] == "link_validated"
        ]
        assert len(validated_two) == 1
        assert validated_two[0]["account_id"] == 2


def history_one_text(payload: dict[str, Any]) -> str:
    import json

    return json.dumps(payload)


def test_validation_marks_only_the_validated_account_unauthorized(api) -> None:
    # The API fixture has no fake client factory; this test uses the request
    # path only to confirm validation requires a connected session. Fatal auth
    # handling is verified with the fake client in the next test.
    seed_account(api.settings, 1, "alice", connected=False)
    assert add_links(api, 1, PUBLIC_URL).status_code == 200
    link_id = link_id_for(api, 1, "alpha_group")

    response = api.client.post(
        f"/api/v1/accounts/1/links/{link_id}/validate",
        headers=api.headers,
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "not_connected"


def test_fatal_auth_validation_marks_account_attention_and_blocks_further_calls(
    make_settings,
    token,
) -> None:
    settings: Settings = make_settings()
    world = FakeTelegramWorld()
    world.entity_errors["revoked_group"] = errors.AuthKeyInvalidError(request=None)
    app = create_app(
        settings,
        telegram_client_factory=world.factory,
        queue_worker_factory=lambda _queue, _auth: StubWorker(),
    )
    headers = {TOKEN_HEADER_NAME: token}
    with TestClient(app, base_url="http://127.0.0.1") as client:
        seed_account(settings, 1, "alice", connected=True, session_string="SESSION-ALICE")
        assert add_links(
            client, 1, "https://t.me/revoked_group", headers
        ).status_code == 200
        link_id = link_id_for(settings, 1, "revoked_group")

        validated = client.post(
            f"/api/v1/accounts/1/links/{link_id}/validate",
            headers=headers,
        )
        assert validated.status_code == 200, validated.text
        link = validated.json()["link"]
        assert link["status"] == "failed"
        assert link["validation_evidence_code"] == "session_revoked"
        assert link["access_requirement"] == "unknown"

        account_row = db_query(
            settings,
            "SELECT is_authorized, connection_status FROM telegram_account WHERE id = 1",
        )[0]
        assert account_row == (0, "attention")

        retry = client.post(
            f"/api/v1/accounts/1/links/{link_id}/validate",
            headers=headers,
        )
        assert retry.status_code == 409
        assert retry.json()["detail"]["code"] == "not_connected"


def test_override_soft_remove_and_readd_reuses_link_row(api) -> None:
    seed_account(api.settings, 1, "alice", connected=False)
    assert add_links(api, 1, PUBLIC_URL).status_code == 200
    link_id = link_id_for(api, 1, "alpha_group")

    overridden = api.client.put(
        f"/api/v1/accounts/1/links/{link_id}/override",
        json={"status": "active", "note": "  confirmed manually  "},
        headers=api.headers,
    )
    assert overridden.status_code == 200, overridden.text
    link = overridden.json()["link"]
    assert link["status"] == "pending_validation"
    assert link["effective_status"] == "active"
    assert link["manual_override_status"] == "active"
    assert link["manual_override_note"] == "confirmed manually"
    assert link["manual_override_at"] is not None

    filtered = api.client.get(
        "/api/v1/accounts/1/links",
        params={"status": "active"},
        headers=api.headers,
    ).json()
    assert filtered["total"] == 1
    assert filtered["links"][0]["id"] == link_id
    assert filtered["counts"]["active"] == 1
    assert filtered["counts"]["pending_validation"] == 0

    invalid_status = api.client.put(
        f"/api/v1/accounts/1/links/{link_id}/override",
        json={"status": "not_a_status"},
        headers=api.headers,
    )
    assert invalid_status.status_code == 400
    assert invalid_status.json()["detail"]["code"] == "invalid_status"

    cleared = api.client.put(
        f"/api/v1/accounts/1/links/{link_id}/override",
        json={"status": None},
        headers=api.headers,
    )
    assert cleared.status_code == 200, cleared.text
    cleared_link = cleared.json()["link"]
    assert cleared_link["effective_status"] == "pending_validation"
    assert cleared_link["manual_override_status"] is None
    assert cleared_link["manual_override_note"] is None
    assert cleared_link["manual_override_at"] is None

    removed = api.client.delete(
        f"/api/v1/accounts/1/links/{link_id}",
        headers=api.headers,
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["link"]["removed_at"] is not None
    gone = api.client.get(f"/api/v1/accounts/1/links/{link_id}", headers=api.headers)
    assert gone.status_code == 404
    assert gone.json()["detail"]["code"] == "link_not_found"
    assert api.client.get("/api/v1/accounts/1/links", headers=api.headers).json()["total"] == 0
    with_removed = api.client.get(
        "/api/v1/accounts/1/links",
        params={"include_removed": True},
        headers=api.headers,
    ).json()
    assert with_removed["total"] == 1
    assert with_removed["links"][0]["removed_at"] is not None
    assert with_removed["counts"]["pending_validation"] == 1
    assert with_removed["counts"]["active"] == 0

    readded = add_links(api, 1, PUBLIC_URL)
    assert readded.status_code == 200, readded.text
    assert readded.json()["entries"][0]["status"] == "added"
    assert readded.json()["entries"][0]["link_id"] == link_id
    assert db_query(api.settings, "SELECT COUNT(*) FROM collected_links")[0][0] == 1
    restored = api.client.get(f"/api/v1/accounts/1/links/{link_id}", headers=api.headers)
    assert restored.status_code == 200, restored.text
    assert restored.json()["link"]["removed_at"] is None
    assert restored.json()["link"]["effective_status"] == "pending_validation"


def test_legacy_v1_account_links_are_visible_but_read_only(api) -> None:
    seed_account(api.settings, 1, "alice", connected=False)
    assert add_links(api, 1, f"{PUBLIC_URL}\n{INVITE_URL}").status_code == 200
    public_id = link_id_for(api, 1, "alpha_group")
    db_execute(
        api.settings,
        "UPDATE telegram_account SET account_kind = 'legacy_v1', username = NULL, "
        "telegram_user_id = NULL, is_authorized = 0, connection_status = 'disconnected', "
        "session_file = NULL WHERE id = 1",
    )

    listed = api.client.get("/api/v1/accounts/1/links", headers=api.headers)
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 2
    assert INVITE_HASH not in listed.text
    preview = api.client.post(
        "/api/v1/accounts/1/links/extract",
        json={"text": "https://t.me/gamma_group"},
        headers=api.headers,
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["entries"][0]["status"] == "ready"
    copied = api.client.post(
        f"/api/v1/accounts/1/links/{public_id}/copy",
        headers=api.headers,
    )
    assert copied.status_code == 200, copied.text
    assert copied.json()["url"] == PUBLIC_URL

    blocked = [
        add_links(api, 1, "https://t.me/gamma_group"),
        api.client.post(
            f"/api/v1/accounts/1/links/{public_id}/validate",
            headers=api.headers,
        ),
        api.client.put(
            f"/api/v1/accounts/1/links/{public_id}/override",
            json={"status": "active"},
            headers=api.headers,
        ),
        api.client.delete(f"/api/v1/accounts/1/links/{public_id}", headers=api.headers),
    ]
    for response in blocked:
        assert response.status_code == 409, response.text
        assert response.json()["detail"]["code"] == "legacy_account_read_only"

    assert db_query(api.settings, "SELECT COUNT(*) FROM collected_links")[0][0] == 2
    assert db_query(
        api.settings,
        "SELECT manual_override_status, removed_at FROM collected_links WHERE id = ?",
        (public_id,),
    )[0] == (None, None)


def test_missing_key_is_not_recreated_for_link_reads_or_writes(make_settings, token) -> None:
    settings: Settings = make_settings()
    headers = {TOKEN_HEADER_NAME: token}
    with TestClient(make_app(settings), base_url="http://127.0.0.1") as client:
        seed_account(settings, 1, "alice", connected=False)
        added = client.post(
            "/api/v1/accounts/1/links",
            json={"text": f"{PUBLIC_URL}\n{INVITE_URL}"},
            headers=headers,
        )
        assert added.status_code == 200, added.text
        public_id = link_id_for(settings, 1, "alpha_group")
        private_id = int(
            db_query(
                settings,
                "SELECT id FROM collected_links WHERE link_type = 'private_invite'",
            )[0][0]
        )

    assert settings.session_key_path.is_file()
    settings.session_key_path.unlink()
    assert not settings.session_key_path.exists()

    with TestClient(make_app(settings), base_url="http://127.0.0.1") as client:
        extract = client.post(
            "/api/v1/accounts/1/links/extract",
            json={"text": "https://t.me/gamma_group"},
            headers=headers,
        )
        assert extract.status_code == 500
        assert extract.json()["detail"]["code"] == "storage_error"

        write = client.post(
            "/api/v1/accounts/1/links",
            json={"text": "https://t.me/gamma_group"},
            headers=headers,
        )
        assert write.status_code == 500
        assert write.json()["detail"]["code"] == "storage_error"
        assert db_query(settings, "SELECT COUNT(*) FROM collected_links")[0][0] == 2
        assert not settings.session_key_path.exists()

        copy_private = client.post(
            f"/api/v1/accounts/1/links/{private_id}/copy",
            headers=headers,
        )
        assert copy_private.status_code == 500
        assert copy_private.json()["detail"]["code"] == "storage_error"
        assert not settings.session_key_path.exists()

        copy_public = client.post(
            f"/api/v1/accounts/1/links/{public_id}/copy",
            headers=headers,
        )
        assert copy_public.status_code == 200
        assert copy_public.json()["url"] == PUBLIC_URL

        listed = client.get("/api/v1/accounts/1/links", headers=headers)
        assert listed.status_code == 200, listed.text
        private_record = next(
            link for link in listed.json()["links"] if link["link_type"] == "private_invite"
        )
        assert private_record["display"] == "private invite"
        assert not settings.session_key_path.exists()
