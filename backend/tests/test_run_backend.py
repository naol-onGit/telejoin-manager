"""End-to-end process tests for run_backend.py.

These start the real backend as a subprocess, exercising the stdin handshake,
readiness event, authenticated loopback API, graceful shutdown, and the
parent-pipe watch that prevents orphaned backend processes.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
SCRIPT = BACKEND_DIR / "run_backend.py"
TOKEN = "pipe-token-" + "abcdef0123456789" * 3
AUTH_HEADERS = {"X-TeleJoin-Token": TOKEN}


class BackendProcess:
    def __init__(
        self,
        *,
        stdin: Any = subprocess.PIPE,
        extra_env: dict[str, str] | None = None,
    ) -> None:
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("TELEJOIN_")}
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        if extra_env:
            env.update(extra_env)

        self.proc = subprocess.Popen(
            [sys.executable, str(SCRIPT)],
            cwd=str(BACKEND_DIR),
            env=env,
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self._events: queue.Queue[str | None] = queue.Queue()
        self._stderr_lines: list[str] = []
        self._stdout_thread = threading.Thread(target=self._pump_stdout, daemon=True)
        self._stderr_thread = threading.Thread(target=self._pump_stderr, daemon=True)
        self._stdout_thread.start()
        self._stderr_thread.start()

    def _pump_stdout(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self._events.put(line)
        self._events.put(None)

    def _pump_stderr(self) -> None:
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            self._stderr_lines.append(line)

    @property
    def stderr_text(self) -> str:
        return "".join(self._stderr_lines)

    def send_handshake(self, payload: dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()

    def close_stdin(self) -> None:
        if self.proc.stdin is not None:
            self.proc.stdin.close()

    def next_event(self, timeout: float = 30.0) -> dict[str, Any]:
        try:
            line = self._events.get(timeout=timeout)
        except queue.Empty as exc:
            raise AssertionError(
                f"Timed out waiting for backend event. stderr:\n{self.stderr_text}"
            ) from exc
        if line is None:
            raise AssertionError(f"Backend stdout closed unexpectedly. stderr:\n{self.stderr_text}")
        return json.loads(line)

    def wait(self, timeout: float = 30.0) -> int:
        return self.proc.wait(timeout=timeout)

    def force_kill(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if stream is not None and not stream.closed:
                try:
                    stream.close()
                except OSError:
                    pass


def _wait_for_stderr(backend: BackendProcess) -> str:
    backend._stderr_thread.join(timeout=5)  # noqa: SLF001 - test helper
    return backend.stderr_text


def test_missing_handshake_exits_with_configuration_error() -> None:
    backend = BackendProcess(stdin=subprocess.DEVNULL)
    try:
        assert backend.wait(timeout=30) == 2
        assert "No startup handshake received" in _wait_for_stderr(backend)
    finally:
        backend.force_kill()


def test_short_token_in_handshake_is_rejected(tmp_path: Path) -> None:
    backend = BackendProcess()
    try:
        backend.send_handshake({"token": "short", "data_dir": str(tmp_path / "data")})
        assert backend.wait(timeout=30) == 2
        stderr = _wait_for_stderr(backend)
        assert "Handshake token must be between" in stderr
        assert "short" not in stderr
        assert not (tmp_path / "data").exists()
    finally:
        backend.force_kill()


def test_invalid_handshake_json_is_rejected(tmp_path: Path) -> None:
    backend = BackendProcess()
    try:
        assert backend.proc.stdin is not None
        backend.proc.stdin.write("{not-json\n")
        backend.proc.stdin.flush()
        assert backend.wait(timeout=30) == 2
        assert "not valid JSON" in _wait_for_stderr(backend)
    finally:
        backend.force_kill()


def test_handshake_ready_health_and_graceful_shutdown(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    backend = BackendProcess()
    try:
        backend.send_handshake({"token": TOKEN, "data_dir": str(data_dir)})
        event = backend.next_event()

        assert event["event"] == "ready"
        assert event["version"] == "0.1.0"
        assert isinstance(event["pid"], int) and event["pid"] > 0
        assert isinstance(event["port"], int) and 0 < event["port"] < 65536

        base_url = f"http://127.0.0.1:{event['port']}"
        with httpx.Client(timeout=10.0) as client:
            unauthorized = client.get(f"{base_url}/api/v1/health")
            assert unauthorized.status_code == 401
            assert TOKEN.encode() not in unauthorized.content

            docs = client.get(f"{base_url}/docs")
            assert docs.status_code == 404

            health = client.get(f"{base_url}/api/v1/health", headers=AUTH_HEADERS)
            assert health.status_code == 200
            body = health.json()
            assert body["status"] == "ok"
            assert body["database"]["status"] == "ok"
            assert body["database"]["schema_revision"] == "0002_v2_account_ownership"

            shutdown = client.post(f"{base_url}/api/v1/system/shutdown", headers=AUTH_HEADERS)
            assert shutdown.status_code == 202
            assert shutdown.json() == {"status": "shutting_down"}

        assert backend.wait(timeout=30) == 0
    finally:
        backend.force_kill()

    assert (data_dir / "database" / "telejoin.db").is_file()
    log_file = data_dir / "logs" / "backend.log"
    assert log_file.is_file()
    log_text = log_file.read_text(encoding="utf-8")
    assert "Backend starting" in log_text
    assert "Backend stopped" in log_text
    assert TOKEN not in log_text
    assert "uvicorn.access" in log_text


def test_closing_stdin_stops_backend_and_releases_port(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    backend = BackendProcess()
    try:
        backend.send_handshake({"token": TOKEN, "data_dir": str(data_dir)})
        event = backend.next_event()
        assert event["event"] == "ready"

        backend.close_stdin()

        assert backend.wait(timeout=30) == 0
        with pytest.raises(httpx.HTTPError):
            httpx.get(
                f"http://127.0.0.1:{event['port']}/api/v1/health",
                headers=AUTH_HEADERS,
                timeout=2.0,
            )
    finally:
        backend.force_kill()


def test_environment_token_mode_supports_local_development(tmp_path: Path) -> None:
    data_dir = tmp_path / "devdata"
    backend = BackendProcess(
        stdin=subprocess.DEVNULL,
        extra_env={
            "TELEJOIN_TOKEN": TOKEN,
            "TELEJOIN_DATA_DIR": str(data_dir),
            "TELEJOIN_LOG_LEVEL": "INFO",
        },
    )
    try:
        event = backend.next_event()
        assert event["event"] == "ready"

        base_url = f"http://127.0.0.1:{event['port']}"
        health = httpx.get(f"{base_url}/api/v1/health", headers=AUTH_HEADERS, timeout=10.0)
        assert health.status_code == 200

        shutdown = httpx.post(f"{base_url}/api/v1/system/shutdown", headers=AUTH_HEADERS, timeout=10.0)
        assert shutdown.status_code == 202

        assert backend.wait(timeout=30) == 0
    finally:
        backend.force_kill()

    assert (data_dir / "database" / "telejoin.db").is_file()
