"""Tests for the authenticated loopback API and application startup."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Callable

import pytest
from fastapi.testclient import TestClient

from app import __version__
from app.config import Settings
from app.logging_config import LOG_FILE_NAME
from app.main import create_app
from app.services.security_service import TOKEN_HEADER_NAME


@pytest.fixture
def api(make_settings: Callable[..., Settings]):
    settings = make_settings()
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client, settings, app


def test_health_requires_token(api) -> None:
    client, _settings, _app = api

    response = client.get("/api/v1/health")

    assert response.status_code == 401
    assert response.json() == {"detail": "Unauthorized"}
    assert response.headers["www-authenticate"] == "Token"


@pytest.mark.parametrize("bad_token", ["", "wrong-token", "test-token-" + "x" * 40])
def test_health_rejects_wrong_token(api, bad_token: str) -> None:
    client, _settings, _app = api

    response = client.get("/api/v1/health", headers={TOKEN_HEADER_NAME: bad_token})

    assert response.status_code == 401


def test_health_returns_status_for_authorized_request(api, token: str) -> None:
    client, _settings, _app = api

    response = client.get("/api/v1/health", headers={TOKEN_HEADER_NAME: token})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "telejoin-backend"
    assert body["version"] == __version__
    assert body["uptime_seconds"] >= 0
    assert body["database"] == {"status": "ok", "schema_revision": "0002_v2_account_ownership"}


def test_security_headers_are_present(api, token: str) -> None:
    client, _settings, _app = api

    response = client.get("/api/v1/health", headers={TOKEN_HEADER_NAME: token})

    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cross-origin-resource-policy"] == "same-origin"
    assert response.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert "camera=()" in response.headers["permissions-policy"]


def test_oversized_request_body_is_rejected(api, token: str) -> None:
    client, _settings, _app = api
    headers = {TOKEN_HEADER_NAME: token}

    response = client.post(
        "/api/v1/queue/links/preview",
        headers=headers,
        content=b"x" * (1_048_576 + 1),
    )
    assert response.status_code == 413
    assert response.json() == {"detail": "Request body is too large"}


def test_oversized_streamed_request_body_is_rejected(api, token: str) -> None:
    client, _settings, _app = api
    headers = {TOKEN_HEADER_NAME: token}

    def chunks():
        yield b"x" * 600_000
        yield b"x" * 600_000

    response = client.post(
        "/api/v1/queue/links/preview",
        headers=headers,
        content=chunks(),
    )
    assert response.status_code == 413
    assert response.json() == {"detail": "Request body is too large"}


def test_valid_request_body_within_limit_is_processed(api, token: str) -> None:
    client, _settings, _app = api

    response = client.post(
        "/api/v1/queue/links/preview",
        headers={TOKEN_HEADER_NAME: token},
        json={"text": "https://t.me/telejoin_security_check"},
    )
    assert response.status_code == 200


def test_unknown_request_fields_are_rejected(api, token: str) -> None:
    client, _settings, _app = api

    response = client.post(
        "/api/v1/queue/links/preview",
        headers={TOKEN_HEADER_NAME: token},
        json={"text": "https://t.me/telejoin_security_check", "unexpected": True},
    )
    assert response.status_code == 422

    start = client.post(
        "/api/v1/queue/start",
        headers={TOKEN_HEADER_NAME: token},
        json={"confirmed": True, "unexpected": True},
    )
    assert start.status_code == 422


def test_interactive_docs_are_disabled(api, token: str) -> None:
    client, _settings, _app = api
    headers = {TOKEN_HEADER_NAME: token}

    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path, headers=headers).status_code == 404


def test_unknown_route_returns_404(api, token: str) -> None:
    client, _settings, _app = api

    assert client.get("/api/v1/does-not-exist", headers={TOKEN_HEADER_NAME: token}).status_code == 404
    assert client.get("/").status_code == 404


def test_untrusted_host_header_is_rejected(api, token: str) -> None:
    client, _settings, _app = api

    for host in ("evil.example", "testserver"):
        response = client.get(
            "/api/v1/health",
            headers={TOKEN_HEADER_NAME: token, "host": host},
        )
        assert response.status_code == 400, host


def test_shutdown_requires_token(api) -> None:
    client, _settings, app = api

    response = client.post("/api/v1/system/shutdown")

    assert response.status_code == 401
    assert app.state.shutdown_event.is_set() is False


def test_shutdown_sets_event(api, token: str) -> None:
    client, _settings, app = api

    response = client.post("/api/v1/system/shutdown", headers={TOKEN_HEADER_NAME: token})

    assert response.status_code == 202
    assert response.json() == {"status": "shutting_down"}
    assert app.state.shutdown_event.is_set() is True


def test_startup_creates_directories_database_and_log(api, token: str) -> None:
    client, settings, _app = api
    client.get("/api/v1/health", headers={TOKEN_HEADER_NAME: token})

    for directory in (
        settings.database_dir,
        settings.sessions_dir,
        settings.logs_dir,
        settings.backups_dir,
        settings.config_dir,
    ):
        assert directory.is_dir()
    assert settings.database_path.is_file()

    log_text = (settings.logs_dir / LOG_FILE_NAME).read_text(encoding="utf-8")
    assert log_text.strip() != ""
    assert "Backend starting" in log_text
    assert "Database ready" in log_text
    # Neither the token nor the authorization header value may appear in logs.
    assert token not in log_text


def test_health_reports_degraded_when_database_check_fails(api, token: str, monkeypatch) -> None:
    client, _settings, _app = api

    async def failing_check(_engine) -> bool:
        return False

    monkeypatch.setattr("app.api.routes.check_database_connection", failing_check)

    response = client.get("/api/v1/health", headers={TOKEN_HEADER_NAME: token})

    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["database"] == {"status": "unavailable", "schema_revision": "0002_v2_account_ownership"}


def test_startup_failure_is_logged_and_propagated(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()
    # Make the database path a directory so SQLite cannot open it.
    settings.database_dir.mkdir(parents=True)
    (settings.database_path).mkdir()

    app = create_app(settings)

    with pytest.raises(Exception):
        with TestClient(app, base_url="http://127.0.0.1"):
            pass

    log_text = (settings.logs_dir / LOG_FILE_NAME).read_text(encoding="utf-8")
    assert "Backend startup failed" in log_text
    assert settings.token.get_secret_value() not in log_text


def test_database_survives_application_restart(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()
    first_app = create_app(settings)
    with TestClient(first_app, base_url="http://127.0.0.1"):
        pass

    connection = sqlite3.connect(str(settings.database_path))
    try:
        connection.execute(
            "INSERT INTO app_settings (key, value_json, updated_at) VALUES ('theme', '\"dark\"', '2026-01-01')"
        )
        connection.commit()
    finally:
        connection.close()

    second_app = create_app(settings)
    with TestClient(second_app, base_url="http://127.0.0.1") as client:
        response = client.get(
            "/api/v1/health",
            headers={TOKEN_HEADER_NAME: settings.token.get_secret_value()},
        )
        assert response.status_code == 200

    connection = sqlite3.connect(str(settings.database_path))
    try:
        row = connection.execute("SELECT value_json FROM app_settings WHERE key = 'theme'").fetchone()
    finally:
        connection.close()
    assert row == ('"dark"',)
