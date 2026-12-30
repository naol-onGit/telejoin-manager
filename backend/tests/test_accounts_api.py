"""Tests for V2 application credentials and multi-account sign-in APIs."""

from __future__ import annotations

import sqlite3
import sys
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient
from telethon import errors

from app.config import Settings
from app.main import create_app
from app.services.session_crypto import MAGIC
from app.services.security_service import TOKEN_HEADER_NAME

pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Telegram session storage uses Windows DPAPI",
)

API_ID = 123456
API_HASH = "0123456789abcdef0123456789abcdef"
PHONE_A = "+1 (415) 555-0123"
PHONE_B = "+44 20 7946 0958"
CODE = "13579"
PASSWORD = "hunter2-two-step"


def make_user(user_id: int, username: str, first: str, last: str = "Member") -> Any:
    return SimpleNamespace(
        id=user_id,
        username=username,
        first_name=first,
        last_name=last,
        phone=None,
    )


USER_A = make_user(111111, "alice", "Alice")
USER_B = make_user(222222, "bob", "Bob")


class FakeSession:
    def __init__(self, value: str) -> None:
        self.value = value

    def save(self) -> str:
        return self.value


@dataclass
class FakeBehavior:
    user: Any = field(default_factory=lambda: USER_A)
    session_string: str = "SESSION-A-0123456789abcdef"
    send_code_error: BaseException | None = None
    code_error: BaseException | None = None
    password_error: BaseException | None = None
    connect_error: BaseException | None = None
    password_required: bool = False
    authorized: bool = True


class FakeClient:
    instances: ClassVar[list[FakeClient]] = []

    def __init__(
        self,
        session_string: str,
        api_id: int,
        api_hash: str,
        behavior: FakeBehavior,
    ) -> None:
        self.session_string = session_string
        self.api_id = api_id
        self.api_hash = api_hash
        self.behavior = behavior
        self.session = FakeSession(behavior.session_string)
        self.connected = False
        self.disconnected = False
        self.logged_out = False
        self.send_code_calls: list[str] = []
        self.sign_in_calls: list[dict[str, Any]] = []
        FakeClient.instances.append(self)

    async def connect(self) -> None:
        if self.behavior.connect_error is not None:
            raise self.behavior.connect_error
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False
        self.disconnected = True

    async def send_code_request(self, phone: str) -> Any:
        self.send_code_calls.append(phone)
        if self.behavior.send_code_error is not None:
            raise self.behavior.send_code_error
        return SimpleNamespace(
            phone_code_hash="fake-phone-code-hash",
            type=object(),
            timeout=60,
            next_type=None,
        )

    async def sign_in(self, **kwargs: Any) -> Any:
        self.sign_in_calls.append(kwargs)
        if "password" in kwargs:
            if self.behavior.password_error is not None:
                raise self.behavior.password_error
            return self.behavior.user
        if self.behavior.code_error is not None:
            raise self.behavior.code_error
        if self.behavior.password_required:
            raise errors.SessionPasswordNeededError(request=None)
        return self.behavior.user

    async def get_me(self) -> Any:
        return self.behavior.user

    async def is_user_authorized(self) -> bool:
        return self.behavior.authorized

    async def log_out(self) -> bool:
        self.logged_out = True
        return True


def make_factory(behavior: FakeBehavior):
    def factory(session_string: str, api_id: int, api_hash: str) -> FakeClient:
        return FakeClient(session_string, api_id, api_hash, behavior)

    return factory


@pytest.fixture(autouse=True)
def reset_fake_clients() -> None:
    FakeClient.instances.clear()
    yield
    FakeClient.instances.clear()


@pytest.fixture
def api(make_settings, token):
    behavior = FakeBehavior()
    settings: Settings = make_settings()
    app = create_app(settings, telegram_client_factory=make_factory(behavior))
    headers = {TOKEN_HEADER_NAME: token}
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield SimpleNamespace(
            client=client,
            settings=settings,
            behavior=behavior,
            headers=headers,
        )


def configure_credentials(api) -> None:
    response = api.client.put(
        "/api/v1/telegram/credentials",
        json={"api_id": API_ID, "api_hash": API_HASH},
        headers=api.headers,
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"configured": True}


def begin_login(
    api,
    *,
    user: Any = USER_A,
    session_string: str = "SESSION-A-0123456789abcdef",
    phone: str = PHONE_A,
    account_id: int | None = None,
) -> Any:
    api.behavior.user = user
    api.behavior.session_string = session_string
    payload: dict[str, Any] = {"phone": phone}
    if account_id is not None:
        payload["account_id"] = account_id
    return api.client.post(
        "/api/v1/accounts/auth/start",
        json=payload,
        headers=api.headers,
    )


def finish_login(
    api,
    *,
    user: Any = USER_A,
    session_string: str = "SESSION-A-0123456789abcdef",
    phone: str = PHONE_A,
    account_id: int | None = None,
):
    started = begin_login(
        api,
        user=user,
        session_string=session_string,
        phone=phone,
        account_id=account_id,
    )
    assert started.status_code == 202, started.text
    api.behavior.user = user
    api.behavior.session_string = session_string
    return api.client.post(
        "/api/v1/accounts/auth/verify-code",
        json={"code": CODE},
        headers=api.headers,
    )


def db_rows(settings: Settings, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    connection = sqlite3.connect(str(settings.database_path))
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()


def db_execute(settings: Settings, sql: str, params: tuple[Any, ...] = ()) -> None:
    connection = sqlite3.connect(str(settings.database_path))
    try:
        connection.execute(sql, params)
        connection.commit()
    finally:
        connection.close()


def test_new_account_endpoints_require_token(api) -> None:
    requests = [
        ("get", "/api/v1/telegram/credentials", None),
        ("put", "/api/v1/telegram/credentials", {"api_id": API_ID, "api_hash": API_HASH}),
        ("delete", "/api/v1/telegram/credentials", None),
        ("get", "/api/v1/accounts", None),
        ("post", "/api/v1/accounts/auth/start", {"phone": PHONE_A}),
        ("post", "/api/v1/accounts/auth/verify-code", {"code": CODE}),
        ("post", "/api/v1/accounts/auth/verify-password", {"password": PASSWORD}),
        ("post", "/api/v1/accounts/auth/cancel", None),
        ("post", "/api/v1/accounts/1/verify", None),
        ("post", "/api/v1/accounts/1/disconnect", None),
        ("delete", "/api/v1/accounts/1", None),
    ]
    for method, path, payload in requests:
        kwargs = {"json": payload} if payload is not None else {}
        response = getattr(api.client, method)(path, **kwargs)
        assert response.status_code == 401, (method, path, response.text)


def test_credentials_configure_status_and_delete(api) -> None:
    status = api.client.get("/api/v1/telegram/credentials", headers=api.headers)
    assert status.status_code == 200
    assert status.json() == {"configured": False}

    invalid = api.client.put(
        "/api/v1/telegram/credentials",
        json={"api_id": 0, "api_hash": API_HASH},
        headers=api.headers,
    )
    assert invalid.status_code == 422

    extra = api.client.put(
        "/api/v1/telegram/credentials",
        json={"api_id": API_ID, "api_hash": API_HASH, "phone": PHONE_A},
        headers=api.headers,
    )
    assert extra.status_code == 422

    configure_credentials(api)
    assert api.client.get("/api/v1/telegram/credentials", headers=api.headers).json() == {
        "configured": True
    }
    assert api.settings.telegram_credentials_path.is_file()
    raw = api.settings.telegram_credentials_path.read_bytes()
    assert raw.startswith(MAGIC)
    assert API_HASH.encode("utf-8") not in raw

    deleted = api.client.delete("/api/v1/telegram/credentials", headers=api.headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"configured": False}
    assert not api.settings.telegram_credentials_path.exists()


def test_account_auth_requires_saved_credentials(api) -> None:
    response = begin_login(api)

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == "credentials_missing"
    assert FakeClient.instances == []


def test_saving_new_credentials_cancels_pending_login(api) -> None:
    configure_credentials(api)
    started = begin_login(api)
    assert started.status_code == 202
    pending_client = FakeClient.instances[-1]

    updated = api.client.put(
        "/api/v1/telegram/credentials",
        json={"api_id": 654321, "api_hash": "fedcba9876543210fedcba9876543210"},
        headers=api.headers,
    )
    assert updated.status_code == 200
    assert pending_client.disconnected is True

    verify = api.client.post(
        "/api/v1/accounts/auth/verify-code",
        json={"code": CODE},
        headers=api.headers,
    )
    assert verify.status_code == 409
    assert verify.json()["detail"]["code"] == "no_pending_login"
    assert not api.settings.sessions_dir.exists() or not any(
        api.settings.sessions_dir.iterdir()
    )
    # The newer credentials remain stored.
    assert api.settings.telegram_credentials_path.is_file()


def test_credentials_survive_restart(make_settings, token) -> None:
    settings: Settings = make_settings()
    headers = {TOKEN_HEADER_NAME: token}
    with TestClient(create_app(settings, telegram_client_factory=make_factory(FakeBehavior())), base_url="http://127.0.0.1") as client:
        response = client.put(
            "/api/v1/telegram/credentials",
            json={"api_id": API_ID, "api_hash": API_HASH},
            headers=headers,
        )
        assert response.status_code == 200
    with TestClient(create_app(settings, telegram_client_factory=make_factory(FakeBehavior())), base_url="http://127.0.0.1") as client:
        assert client.get("/api/v1/telegram/credentials", headers=headers).json() == {
            "configured": True
        }


def test_missing_key_is_not_recreated_for_auth_writes(api) -> None:
    configure_credentials(api)
    assert finish_login(api, user=USER_A, session_string="SESSION-A").status_code == 200
    credentials_path = api.settings.telegram_credentials_path
    session_a = api.settings.sessions_dir / "telegram.session.enc"
    credentials_bytes = credentials_path.read_bytes()
    session_bytes = session_a.read_bytes()

    api.settings.session_key_path.unlink()
    update = api.client.put(
        "/api/v1/telegram/credentials",
        json={"api_id": API_ID, "api_hash": API_HASH},
        headers=api.headers,
    )
    assert update.status_code == 500
    assert update.json()["detail"]["code"] == "storage_error"
    assert not api.settings.session_key_path.exists()
    assert credentials_path.read_bytes() == credentials_bytes

    # V1 inline credentials bypass the saved-credentials read; the write path
    # must still refuse to create a replacement key over existing secrets.
    api.behavior.user = USER_B
    api.behavior.session_string = "SESSION-B"
    started = api.client.post(
        "/api/v1/telegram/auth/start",
        json={"api_id": API_ID, "api_hash": API_HASH, "phone": PHONE_B},
        headers=api.headers,
    )
    assert started.status_code == 202, started.text
    completed = api.client.post(
        "/api/v1/telegram/auth/verify-code",
        json={"code": CODE},
        headers=api.headers,
    )
    assert completed.status_code == 500, completed.text
    assert completed.json()["detail"]["code"] == "storage_error"
    assert not api.settings.session_key_path.exists()
    assert not (api.settings.sessions_dir / "account-2.session.enc").exists()
    assert credentials_path.read_bytes() == credentials_bytes
    assert session_a.read_bytes() == session_bytes
    accounts = api.client.get("/api/v1/accounts", headers=api.headers).json()["accounts"]
    assert [(item["id"], item["username"]) for item in accounts] == [(1, "alice")]


def test_add_two_accounts_with_isolated_encrypted_sessions(api) -> None:
    configure_credentials(api)
    first = finish_login(api, user=USER_A, session_string="SESSION-A-0123456789")
    assert first.status_code == 200, first.text
    first_body = first.json()
    account_a = first_body["account"]
    assert first_body["status"] == "connected"
    assert account_a["id"] == 1
    assert account_a["account_kind"] == "telegram"
    assert account_a["connection_status"] == "connected"
    assert account_a["connected"] is True
    assert account_a["read_only"] is False
    assert account_a["username"] == "alice"
    assert account_a["phone_masked"] == "+14***23"

    second = finish_login(
        api,
        user=USER_B,
        session_string="SESSION-B-9876543210",
        phone=PHONE_B,
    )
    assert second.status_code == 200, second.text
    account_b = second.json()["account"]
    assert account_b["id"] == 2
    assert account_b["username"] == "bob"
    assert account_b["connected"] is True

    accounts = api.client.get("/api/v1/accounts", headers=api.headers).json()["accounts"]
    assert [account["id"] for account in accounts] == [1, 2]
    assert all(account["connected"] for account in accounts)
    assert all(account["connection_status"] == "connected" for account in accounts)

    session_a = api.settings.sessions_dir / "telegram.session.enc"
    session_b = api.settings.sessions_dir / "account-2.session.enc"
    assert session_a.is_file() and session_b.is_file()
    assert session_a != session_b
    for path, secret in (
        (session_a, "SESSION-A-0123456789"),
        (session_b, "SESSION-B-9876543210"),
    ):
        raw = path.read_bytes()
        assert raw.startswith(MAGIC)
        assert secret.encode("utf-8") not in raw

    # The V1-compatible endpoint still reports the primary account only.
    legacy_status = api.client.get("/api/v1/telegram/account", headers=api.headers).json()
    assert legacy_status["connected"] is True
    assert legacy_status["account"]["username"] == "alice"
    assert legacy_status["credentials_saved"] is True

    # Each account verifies with its own encrypted session.
    FakeClient.instances.clear()
    api.behavior.user = USER_B
    verified_b = api.client.post(
        "/api/v1/accounts/2/verify",
        headers=api.headers,
    )
    assert verified_b.status_code == 200, verified_b.text
    assert verified_b.json()["account"]["username"] == "bob"
    client = FakeClient.instances[-1]
    assert client.session_string == "SESSION-B-9876543210"
    assert (client.api_id, client.api_hash) == (API_ID, API_HASH)

    FakeClient.instances.clear()
    api.behavior.user = USER_A
    verified_a = api.client.post(
        "/api/v1/accounts/1/verify",
        headers=api.headers,
    )
    assert verified_a.status_code == 200, verified_a.text
    assert verified_a.json()["account"]["username"] == "alice"
    assert FakeClient.instances[-1].session_string == "SESSION-A-0123456789"


def test_disconnect_remove_and_readd_keep_account_data_row(api) -> None:
    configure_credentials(api)
    assert finish_login(api, user=USER_A, session_string="SESSION-A").status_code == 200
    assert finish_login(api, user=USER_B, session_string="SESSION-B", phone=PHONE_B).status_code == 200
    session_a = api.settings.sessions_dir / "telegram.session.enc"
    session_b = api.settings.sessions_dir / "account-2.session.enc"

    FakeClient.instances.clear()
    disconnected = api.client.post("/api/v1/accounts/2/disconnect", headers=api.headers)
    assert disconnected.status_code == 200, disconnected.text
    account_b = disconnected.json()["account"]
    assert account_b["id"] == 2
    assert account_b["connected"] is False
    assert account_b["connection_status"] == "disconnected"
    assert FakeClient.instances[-1].session_string == "SESSION-B"
    assert FakeClient.instances[-1].logged_out is True
    assert session_a.is_file()
    assert not session_b.exists()

    accounts = api.client.get("/api/v1/accounts", headers=api.headers).json()["accounts"]
    assert [(item["id"], item["connected"]) for item in accounts] == [(1, True), (2, False)]
    assert accounts[1]["username"] == "bob"

    # Verifying an intentionally disconnected account does not turn it into an error state.
    retry_verify = api.client.post(
        "/api/v1/accounts/2/verify",
        headers=api.headers,
    )
    assert retry_verify.status_code == 409
    assert retry_verify.json()["detail"]["code"] == "not_connected"
    accounts = api.client.get("/api/v1/accounts", headers=api.headers).json()["accounts"]
    assert [(item["id"], item["connected"], item["connection_status"]) for item in accounts] == [
        (1, True, "connected"),
        (2, False, "disconnected"),
    ]

    # The V1 view hides an explicitly disconnected primary account only when it is primary;
    # here account 1 is still connected.
    assert api.client.get("/api/v1/telegram/account", headers=api.headers).json()["connected"] is True

    # Re-adding the same Telegram user reuses the existing row and session slot.
    readded = finish_login(api, user=USER_B, session_string="SESSION-B2", phone=PHONE_B)
    assert readded.status_code == 200, readded.text
    assert readded.json()["account"]["id"] == 2
    assert session_b.is_file()
    assert len(api.client.get("/api/v1/accounts", headers=api.headers).json()["accounts"]) == 2

    removed = api.client.delete("/api/v1/accounts/2", headers=api.headers)
    assert removed.status_code == 200, removed.text
    removed_body = removed.json()["account"]
    assert removed_body["id"] == 2
    assert removed_body["connection_status"] == "removed"
    assert removed_body["connected"] is False
    assert removed_body["removed_at"] is not None
    assert not session_b.exists()
    assert session_a.is_file()

    active = api.client.get("/api/v1/accounts", headers=api.headers).json()["accounts"]
    assert [item["id"] for item in active] == [1]
    rows = db_rows(
        api.settings,
        "SELECT id, connection_status, removed_at FROM telegram_account ORDER BY id",
    )
    assert rows[0] == (1, "connected", None)
    assert rows[1][0] == 2 and rows[1][1] == "removed" and rows[1][2] is not None

    # The row is retained; signing in again resurrects it without creating a duplicate.
    resurrected = finish_login(api, user=USER_B, session_string="SESSION-B3", phone=PHONE_B)
    assert resurrected.status_code == 200, resurrected.text
    assert resurrected.json()["account"]["id"] == 2
    assert resurrected.json()["account"]["removed_at"] is None
    assert len(api.client.get("/api/v1/accounts", headers=api.headers).json()["accounts"]) == 2


def test_reauth_existing_account_and_reject_mismatch(api) -> None:
    configure_credentials(api)
    first = finish_login(api, user=USER_A, session_string="SESSION-A")
    account_id = first.json()["account"]["id"]
    session_a = api.settings.sessions_dir / "telegram.session.enc"
    original_bytes = session_a.read_bytes()

    api.behavior.user = USER_B
    api.behavior.session_string = "SESSION-WRONG-USER"
    started = begin_login(api, user=USER_B, account_id=account_id)
    assert started.status_code == 202, started.text
    mismatch = api.client.post(
        "/api/v1/accounts/auth/verify-code",
        json={"code": CODE},
        headers=api.headers,
    )
    assert mismatch.status_code == 409
    assert mismatch.json()["detail"]["code"] == "account_mismatch"
    assert session_a.read_bytes() == original_bytes
    accounts = api.client.get("/api/v1/accounts", headers=api.headers).json()["accounts"]
    assert len(accounts) == 1
    assert accounts[0]["username"] == "alice"

    # Re-authenticating the same account updates it in place.
    reauth = finish_login(
        api,
        user=USER_A,
        session_string="SESSION-A-NEW",
        account_id=account_id,
    )
    assert reauth.status_code == 200, reauth.text
    assert reauth.json()["account"]["id"] == account_id
    assert reauth.json()["account"]["username"] == "alice"
    assert len(api.client.get("/api/v1/accounts", headers=api.headers).json()["accounts"]) == 1


def test_legacy_v1_account_is_hidden_read_only_and_never_overwritten(api) -> None:
    db_execute(
        api.settings,
        "INSERT INTO telegram_account "
        "(id, display_name, is_authorized, account_kind, connection_status, created_at, updated_at) "
        "VALUES (1, 'Legacy V1 data', 0, 'legacy_v1', 'disconnected', "
        "'2026-12-20T00:00:00+00:00', '2026-12-20T00:00:00+00:00')",
    )
    configure_credentials(api)

    accounts = api.client.get("/api/v1/accounts", headers=api.headers).json()["accounts"]
    assert len(accounts) == 1
    assert accounts[0]["id"] == 1
    assert accounts[0]["account_kind"] == "legacy_v1"
    assert accounts[0]["read_only"] is True
    assert accounts[0]["connected"] is False

    legacy_status = api.client.get("/api/v1/telegram/account", headers=api.headers).json()
    assert legacy_status["connected"] is False
    assert legacy_status["account"] is None

    forbidden = [
        begin_login(api, account_id=1),
        api.client.post("/api/v1/accounts/1/verify", headers=api.headers),
        api.client.post("/api/v1/accounts/1/disconnect", headers=api.headers),
        api.client.delete("/api/v1/accounts/1", headers=api.headers),
    ]
    for response in forbidden:
        assert response.status_code == 409, response.text
        assert response.json()["detail"]["code"] == "legacy_account_read_only"

    other = begin_login(api, user=USER_B, session_string="SESSION-B", phone=PHONE_B)
    assert other.status_code == 202, other.text
    assert other.json()["target_account_id"] is None
    verified = api.client.post(
        "/api/v1/accounts/auth/verify-code",
        json={"code": CODE},
        headers=api.headers,
    )
    assert verified.status_code == 200, verified.text
    created = verified.json()["account"]
    assert created["id"] == 2
    assert created["account_kind"] == "telegram"
    assert created["username"] == "bob"
    assert (api.settings.sessions_dir / "account-2.session.enc").is_file()

    legacy_row = db_rows(
        api.settings,
        "SELECT id, display_name, account_kind, is_authorized FROM telegram_account WHERE id = 1",
    )
    assert legacy_row == [(1, "Legacy V1 data", "legacy_v1", 0)]
    legacy_status = api.client.get("/api/v1/telegram/account", headers=api.headers).json()
    assert legacy_status["connected"] is True
    assert legacy_status["account"]["username"] == "bob"


def test_v1_primary_login_rejects_another_saved_account(api) -> None:
    configure_credentials(api)
    assert finish_login(api, user=USER_A, session_string="SESSION-A").status_code == 200
    assert finish_login(
        api,
        user=USER_B,
        session_string="SESSION-B",
        phone=PHONE_B,
    ).status_code == 200
    session_a = api.settings.sessions_dir / "telegram.session.enc"
    session_b = api.settings.sessions_dir / "account-2.session.enc"
    bytes_a = session_a.read_bytes()
    bytes_b = session_b.read_bytes()

    started = api.client.post(
        "/api/v1/telegram/auth/start",
        json={"phone": PHONE_B},
        headers=api.headers,
    )
    assert started.status_code == 202, started.text
    api.behavior.user = USER_B
    api.behavior.session_string = "SESSION-B-V1"
    conflict = api.client.post(
        "/api/v1/telegram/auth/verify-code",
        json={"code": CODE},
        headers=api.headers,
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "account_conflict"
    assert session_a.read_bytes() == bytes_a
    assert session_b.read_bytes() == bytes_b
    accounts = api.client.get("/api/v1/accounts", headers=api.headers).json()["accounts"]
    assert [(item["id"], item["username"]) for item in accounts] == [
        (1, "alice"),
        (2, "bob"),
    ]


def test_two_step_verification_uses_account_envelope(api) -> None:
    configure_credentials(api)
    api.behavior.password_required = True
    started = begin_login(api, user=USER_A, session_string="SESSION-A")
    assert started.status_code == 202

    code_response = api.client.post(
        "/api/v1/accounts/auth/verify-code",
        json={"code": CODE},
        headers=api.headers,
    )
    assert code_response.status_code == 200
    assert code_response.json() == {"status": "password_required", "account": None}

    api.behavior.password_required = False
    password_response = api.client.post(
        "/api/v1/accounts/auth/verify-password",
        json={"password": PASSWORD},
        headers=api.headers,
    )
    assert password_response.status_code == 200, password_response.text
    body = password_response.json()
    assert body["status"] == "connected"
    assert body["account"]["username"] == "alice"
    assert body["account"]["connected"] is True


def test_revoked_and_missing_sessions_are_isolated_per_account(api) -> None:
    configure_credentials(api)
    assert finish_login(api, user=USER_A, session_string="SESSION-A").status_code == 200
    assert finish_login(api, user=USER_B, session_string="SESSION-B", phone=PHONE_B).status_code == 200

    api.behavior.user = USER_B
    api.behavior.authorized = False
    revoked = api.client.post("/api/v1/accounts/2/verify", headers=api.headers)
    assert revoked.status_code == 401
    assert revoked.json()["detail"]["code"] == "session_revoked"

    accounts = api.client.get("/api/v1/accounts", headers=api.headers).json()["accounts"]
    assert [(item["id"], item["connected"], item["connection_status"]) for item in accounts] == [
        (1, True, "connected"),
        (2, False, "attention"),
    ]
    assert api.client.get("/api/v1/telegram/account", headers=api.headers).json()["connected"] is True

    # Re-auth account 2 to restore it, then remove only its session file.
    api.behavior.authorized = True
    restored = finish_login(
        api,
        user=USER_B,
        session_string="SESSION-B-RESTORED",
        phone=PHONE_B,
        account_id=2,
    )
    assert restored.status_code == 200, restored.text
    (api.settings.sessions_dir / "account-2.session.enc").unlink()
    accounts = api.client.get("/api/v1/accounts", headers=api.headers).json()["accounts"]
    assert [(item["id"], item["connected"], item["connection_status"]) for item in accounts] == [
        (1, True, "connected"),
        (2, False, "attention"),
    ]

    verify_missing = api.client.post("/api/v1/accounts/2/verify", headers=api.headers)
    assert verify_missing.status_code == 409
    assert verify_missing.json()["detail"]["code"] == "not_connected"


def test_credentials_delete_blocked_while_accounts_exist(api) -> None:
    configure_credentials(api)
    assert finish_login(api, user=USER_A, session_string="SESSION-A").status_code == 200

    blocked = api.client.delete("/api/v1/telegram/credentials", headers=api.headers)
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "credentials_in_use"
    assert api.settings.telegram_credentials_path.is_file()

    assert api.client.delete("/api/v1/accounts/1", headers=api.headers).status_code == 200
    deleted = api.client.delete("/api/v1/telegram/credentials", headers=api.headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"configured": False}


def test_old_logout_retains_account_row_but_hides_from_v1_status(api) -> None:
    configure_credentials(api)
    assert finish_login(api, user=USER_A, session_string="SESSION-A").status_code == 200

    logout = api.client.post("/api/v1/telegram/logout", headers=api.headers)
    assert logout.status_code == 200
    assert logout.json() == {"status": "disconnected"}
    # Repeating the V1 logout call remains idempotent.
    assert api.client.post("/api/v1/telegram/logout", headers=api.headers).json() == {
        "status": "disconnected"
    }

    legacy_status = api.client.get("/api/v1/telegram/account", headers=api.headers).json()
    assert legacy_status["connected"] is False
    assert legacy_status["account"] is None
    assert legacy_status["credentials_saved"] is True

    # A failed V1 verify after logout keeps the explicit disconnected state.
    retry_verify = api.client.post("/api/v1/telegram/account/verify", headers=api.headers)
    assert retry_verify.status_code == 409
    assert retry_verify.json()["detail"]["code"] == "not_connected"
    legacy_status = api.client.get("/api/v1/telegram/account", headers=api.headers).json()
    assert legacy_status["connected"] is False
    assert legacy_status["account"] is None

    accounts = api.client.get("/api/v1/accounts", headers=api.headers).json()["accounts"]
    assert len(accounts) == 1
    assert accounts[0]["id"] == 1
    assert accounts[0]["username"] == "alice"
    assert accounts[0]["connected"] is False
    assert accounts[0]["connection_status"] == "disconnected"
    assert db_rows(api.settings, "SELECT COUNT(*) FROM telegram_account") == [(1,)]


def test_new_auth_never_logs_or_returns_secrets(api) -> None:
    configure_credentials(api)
    assert finish_login(
        api,
        user=USER_A,
        session_string="SESSION-SECRET-0123456789",
        phone=PHONE_A,
    ).status_code == 200

    log_text = (api.settings.logs_dir / "backend.log").read_text(encoding="utf-8")
    for secret in (API_HASH, CODE, "SESSION-SECRET-0123456789", "+14155550123"):
        assert secret not in log_text
    assert "+14***23" in log_text

    responses = [
        api.client.get("/api/v1/telegram/credentials", headers=api.headers).text,
        api.client.get("/api/v1/accounts", headers=api.headers).text,
        api.client.get("/api/v1/telegram/account", headers=api.headers).text,
    ]
    for body in responses:
        assert API_HASH not in body
        assert "SESSION-SECRET" not in body
