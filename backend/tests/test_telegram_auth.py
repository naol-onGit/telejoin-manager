"""Tests for Telegram sign-in, encrypted persistence, and account lifecycle.

No real Telegram connection is made. A protocol-shaped fake client replaces
Telethon so the tests exercise the service, routes, encryption, and database.
"""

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
from app.services.session_crypto import MAGIC, ProtectedKeyStore
from app.services.security_service import TOKEN_HEADER_NAME

pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Telegram session storage uses Windows DPAPI",
)

API_ID = 123456
API_HASH = "0123456789abcdef0123456789abcdef"
PHONE = "+1 (415) 555-0123"
CLEAN_PHONE = "+14155550123"
MASKED_PHONE = "+14***23"
CODE = "13579"
PASSWORD = "hunter2-two-step"
FAKE_SESSION_STRING = "FAKE-SESSION-STRING-0123456789abcdef0123456789abcdef"


class FakeCodeType:
    pass


class FakeSession:
    def save(self) -> str:
        return FAKE_SESSION_STRING


@dataclass
class FakeBehavior:
    user: Any = field(
        default_factory=lambda: SimpleNamespace(
            id=987654321,
            username="alice",
            first_name="Alice",
            last_name="Example",
            phone="+14155550123",
        )
    )
    send_code_error: BaseException | None = None
    code_error: BaseException | None = None
    password_error: BaseException | None = None
    connect_error: BaseException | None = None
    log_out_error: BaseException | None = None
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
        self.session = FakeSession()
        self.connected = False
        self.disconnected = False
        self.logged_out = False
        self.authorization_checks = 0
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
            type=FakeCodeType(),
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
        self.authorization_checks += 1
        return self.behavior.authorized

    async def log_out(self) -> bool:
        if self.behavior.log_out_error is not None:
            raise self.behavior.log_out_error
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
            app=app,
            behavior=behavior,
            headers=headers,
        )


def start_login(api, *, phone: str = PHONE, include_credentials: bool = True):
    payload: dict[str, Any] = {"phone": phone}
    if include_credentials:
        payload.update({"api_id": API_ID, "api_hash": API_HASH})
    return api.client.post("/api/v1/telegram/auth/start", json=payload, headers=api.headers)


def complete_login(api, *, code: str = CODE) -> dict[str, Any]:
    response = start_login(api)
    assert response.status_code == 202, response.text
    response = api.client.post(
        "/api/v1/telegram/auth/verify-code",
        json={"code": code},
        headers=api.headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def error_detail(response) -> dict[str, Any]:
    body = response.json()
    assert "detail" in body
    return body["detail"]


def test_account_requires_token(api) -> None:
    assert api.client.get("/api/v1/telegram/account").status_code == 401


def test_account_initially_disconnected(api) -> None:
    response = api.client.get("/api/v1/telegram/account", headers=api.headers)

    assert response.status_code == 200
    assert response.json() == {
        "connected": False,
        "account": None,
        "credentials_saved": False,
    }


def test_start_requires_token(api) -> None:
    response = api.client.post(
        "/api/v1/telegram/auth/start",
        json={"api_id": API_ID, "api_hash": API_HASH, "phone": PHONE},
    )
    assert response.status_code == 401


def test_start_rejects_invalid_api_id(api) -> None:
    response = api.client.post(
        "/api/v1/telegram/auth/start",
        json={"api_id": 0, "api_hash": API_HASH, "phone": PHONE},
        headers=api.headers,
    )
    assert response.status_code == 422


def test_start_rejects_invalid_phone(api) -> None:
    response = start_login(api, phone="abc")

    assert response.status_code == 400
    assert error_detail(response)["code"] == "phone_invalid"
    assert FakeClient.instances == []


def test_start_requires_credentials_when_none_saved(api) -> None:
    response = start_login(api, include_credentials=False)

    assert response.status_code == 400
    assert error_detail(response)["code"] == "credentials_missing"


def test_start_sends_code_and_masks_phone(api) -> None:
    response = start_login(api)

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "code_sent"
    assert body["phone_masked"] == MASKED_PHONE
    assert body["timeout_seconds"] == 60
    assert body["code_type"] == "FakeCodeType"

    client = FakeClient.instances[-1]
    assert client.connected is True
    assert client.send_code_calls == [CLEAN_PHONE]
    assert (client.api_id, client.api_hash) == (API_ID, API_HASH)


def test_verify_code_connects_and_stores_encrypted_material(api) -> None:
    body = complete_login(api)

    assert body["status"] == "connected"
    account = body["account"]
    assert account["telegram_user_id"] == 987654321
    assert account["username"] == "alice"
    assert account["display_name"] == "Alice Example"
    assert account["phone_masked"] == MASKED_PHONE
    assert account["connected_at"] is not None
    assert account["last_verified_at"] is not None

    client = FakeClient.instances[-1]
    assert client.disconnected is True

    session_path = api.settings.telegram_session_path
    assert session_path.is_file()
    session_bytes = session_path.read_bytes()
    assert session_bytes.startswith(MAGIC)
    assert FAKE_SESSION_STRING.encode("utf-8") not in session_bytes

    credentials_bytes = api.settings.telegram_credentials_path.read_bytes()
    assert API_HASH.encode("utf-8") not in credentials_bytes

    key = ProtectedKeyStore(api.settings.session_key_path).get()
    assert key not in api.settings.session_key_path.read_bytes()

    status = api.client.get("/api/v1/telegram/account", headers=api.headers).json()
    assert status["connected"] is True
    assert status["credentials_saved"] is True
    assert status["account"]["username"] == "alice"


def test_saved_credentials_are_reused(api) -> None:
    complete_login(api)

    response = start_login(api, include_credentials=False)

    assert response.status_code == 202
    client = FakeClient.instances[-1]
    assert (client.api_id, client.api_hash) == (API_ID, API_HASH)


def test_two_step_verification_flow(api) -> None:
    assert start_login(api).status_code == 202

    api.behavior.password_required = True
    response = api.client.post(
        "/api/v1/telegram/auth/verify-code",
        json={"code": CODE},
        headers=api.headers,
    )
    assert response.status_code == 200
    assert response.json() == {"status": "password_required", "account": None}

    api.behavior.password_required = False
    response = api.client.post(
        "/api/v1/telegram/auth/verify-password",
        json={"password": PASSWORD},
        headers=api.headers,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "connected"
    assert FakeClient.instances[-1].sign_in_calls[-1] == {"password": PASSWORD}


def test_wrong_code_keeps_pending_login(api) -> None:
    assert start_login(api).status_code == 202
    api.behavior.code_error = errors.PhoneCodeInvalidError(request=None)

    response = api.client.post(
        "/api/v1/telegram/auth/verify-code",
        json={"code": "00000"},
        headers=api.headers,
    )
    assert response.status_code == 400
    assert error_detail(response)["code"] == "code_invalid"

    api.behavior.code_error = None
    response = api.client.post(
        "/api/v1/telegram/auth/verify-code",
        json={"code": CODE},
        headers=api.headers,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "connected"


def test_flood_wait_is_surfaced_without_retry(api) -> None:
    api.behavior.send_code_error = errors.FloodWaitError(request=None, capture=42)

    response = start_login(api)

    assert response.status_code == 429
    detail = error_detail(response)
    assert detail["code"] == "flood_wait"
    assert detail["retry_after"] == 42
    assert "42" in detail["message"]


def test_cancel_discards_pending_login(api) -> None:
    assert start_login(api).status_code == 202

    response = api.client.post("/api/v1/telegram/auth/cancel", headers=api.headers)

    assert response.status_code == 200
    assert response.json() == {"status": "cancelled"}
    assert FakeClient.instances[-1].disconnected is True

    response = api.client.post(
        "/api/v1/telegram/auth/verify-code",
        json={"code": CODE},
        headers=api.headers,
    )
    assert response.status_code == 409
    assert error_detail(response)["code"] == "no_pending_login"


def test_verify_code_without_pending_login(api) -> None:
    response = api.client.post(
        "/api/v1/telegram/auth/verify-code",
        json={"code": CODE},
        headers=api.headers,
    )
    assert response.status_code == 409
    assert error_detail(response)["code"] == "no_pending_login"


def test_password_without_pending_login(api) -> None:
    response = api.client.post(
        "/api/v1/telegram/auth/verify-password",
        json={"password": PASSWORD},
        headers=api.headers,
    )
    assert response.status_code == 409
    assert error_detail(response)["code"] == "no_pending_login"


def test_password_before_code_is_rejected(api) -> None:
    assert start_login(api).status_code == 202

    response = api.client.post(
        "/api/v1/telegram/auth/verify-password",
        json={"password": PASSWORD},
        headers=api.headers,
    )
    assert response.status_code == 400
    assert error_detail(response)["code"] == "password_not_required"


def test_invalid_api_credentials_are_reported(api) -> None:
    api.behavior.send_code_error = errors.ApiIdInvalidError(request=None)

    response = start_login(api)

    assert response.status_code == 400
    assert error_detail(response)["code"] == "credentials_invalid"


def test_network_error_is_reported(api) -> None:
    api.behavior.connect_error = ConnectionError("no route to host")

    response = start_login(api)

    assert response.status_code == 502
    assert error_detail(response)["code"] == "network_error"


def test_logout_revokes_and_clears_account(api) -> None:
    complete_login(api)

    response = api.client.post("/api/v1/telegram/logout", headers=api.headers)

    assert response.status_code == 200
    assert response.json() == {"status": "disconnected"}
    assert FakeClient.instances[-1].logged_out is True
    assert not api.settings.telegram_session_path.exists()

    status = api.client.get("/api/v1/telegram/account", headers=api.headers).json()
    assert status["connected"] is False
    assert status["account"] is None
    assert status["credentials_saved"] is True


def test_verify_account_success(api) -> None:
    complete_login(api)

    response = api.client.post("/api/v1/telegram/account/verify", headers=api.headers)

    assert response.status_code == 200
    body = response.json()
    assert body["connected"] is True
    assert body["account"]["username"] == "alice"
    assert FakeClient.instances[-1].authorization_checks == 1


def test_verify_account_revoked_session(api) -> None:
    complete_login(api)
    api.behavior.authorized = False

    response = api.client.post("/api/v1/telegram/account/verify", headers=api.headers)

    assert response.status_code == 401
    assert error_detail(response)["code"] == "session_revoked"

    status = api.client.get("/api/v1/telegram/account", headers=api.headers).json()
    assert status["connected"] is False
    assert status["account"] is not None


def test_missing_session_file_marks_account_unauthorized(api) -> None:
    complete_login(api)
    api.settings.telegram_session_path.unlink()

    status = api.client.get("/api/v1/telegram/account", headers=api.headers).json()

    assert status["connected"] is False
    assert status["account"] is not None

    connection = sqlite3.connect(str(api.settings.database_path))
    try:
        row = connection.execute(
            "SELECT is_authorized FROM telegram_account WHERE id = 1"
        ).fetchone()
    finally:
        connection.close()
    assert row == (0,)


def test_no_telegram_secrets_in_logs(api) -> None:
    complete_login(api)

    log_text = (api.settings.logs_dir / "backend.log").read_text(encoding="utf-8")

    for secret in (API_HASH, CODE, FAKE_SESSION_STRING):
        assert secret not in log_text
    assert MASKED_PHONE in log_text
    assert CLEAN_PHONE not in log_text


def test_account_survives_restart(make_settings, token) -> None:
    settings: Settings = make_settings()
    headers = {TOKEN_HEADER_NAME: token}
    behavior = FakeBehavior()

    first_app = create_app(settings, telegram_client_factory=make_factory(behavior))
    with TestClient(first_app, base_url="http://127.0.0.1") as client:
        response = client.post(
            "/api/v1/telegram/auth/start",
            json={"api_id": API_ID, "api_hash": API_HASH, "phone": PHONE},
            headers=headers,
        )
        assert response.status_code == 202
        response = client.post(
            "/api/v1/telegram/auth/verify-code",
            json={"code": CODE},
            headers=headers,
        )
        assert response.status_code == 200

    second_app = create_app(settings, telegram_client_factory=make_factory(FakeBehavior()))
    with TestClient(second_app, base_url="http://127.0.0.1") as client:
        response = client.get("/api/v1/telegram/account", headers=headers)
        assert response.status_code == 200
        body = response.json()
        assert body["connected"] is True
        assert body["account"]["username"] == "alice"
        assert body["credentials_saved"] is True
