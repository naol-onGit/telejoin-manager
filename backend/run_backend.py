"""Entry point for the local TeleJoin Manager backend.

Electron main starts this process with a private stdin pipe. It writes one
JSON line to stdin:

    {"token": "<per-launch token>", "data_dir": "<path>"}

The pipe is then kept open: if it closes (Electron exited or crashed), the
backend shuts down gracefully instead of becoming an orphaned process.
For manual development, setting TELEJOIN_TOKEN (and optionally
TELEJOIN_DATA_DIR) in the environment is supported instead of the pipe.

stdout is reserved for single-line JSON events consumed by Electron main:
    {"event":"ready","port":<int>,"pid":<int>,"version":"..."}
    {"event":"startup_failed","code":<int>,"message":"..."}
All human-readable logs go to stderr and the rotating backend.log file.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import threading
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import uvicorn  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from app import __version__  # noqa: E402
from app.config import MAX_TOKEN_LENGTH, MIN_TOKEN_LENGTH, Settings  # noqa: E402
from app.main import create_app  # noqa: E402

TOKEN_ENV = "TELEJOIN_TOKEN"
DATA_DIR_ENV = "TELEJOIN_DATA_DIR"
LOOPBACK_HOST = "127.0.0.1"
MAX_HANDSHAKE_BYTES = 64 * 1024
EXIT_CONFIG_ERROR = 2


class HandshakeError(Exception):
    """Raised when the startup handshake or configuration is invalid."""


def emit_event(payload: dict[str, Any]) -> None:
    """Write one JSON event line to stdout for Electron main."""

    try:
        sys.stdout.write(json.dumps(payload, separators=(",", ":"), ensure_ascii=True) + "\n")
        sys.stdout.flush()
    except Exception:  # pragma: no cover - broken pipe during shutdown
        pass


def _describe_validation_error(exc: ValidationError) -> str:
    """Summarize validation errors without echoing secret input values."""

    parts: list[str] = []
    for error in exc.errors(include_input=False, include_url=False, include_context=False):
        location = ".".join(str(item) for item in error.get("loc", ())) or "settings"
        parts.append(f"{location}: {error.get('msg', 'invalid value')}")
    return "; ".join(parts) or "invalid configuration"


def _build_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        raise HandshakeError(f"Invalid configuration: {_describe_validation_error(exc)}") from exc


def _read_stdin_line(stream: Any) -> bytes:
    try:
        return stream.readline(MAX_HANDSHAKE_BYTES + 1)
    except Exception as exc:  # pragma: no cover - unusual pipe failures
        raise HandshakeError(f"Unable to read startup handshake: {exc}") from exc


def read_handshake() -> tuple[Settings, bool]:
    """Resolve settings from the stdin handshake or environment variables.

    Returns ``(settings, watch_stdin)``. ``watch_stdin`` is True when the
    backend was started through the parent pipe and should exit on pipe EOF.
    """

    if os.environ.get(TOKEN_ENV, "").strip():
        settings = _build_settings()
        os.environ.pop(TOKEN_ENV, None)
        return settings, False

    stream = getattr(sys.stdin, "buffer", None)
    raw = _read_stdin_line(stream) if stream is not None else b""
    if not raw.strip():
        raise HandshakeError(
            "No startup handshake received. Electron must send a JSON line with "
            f"'token' and 'data_dir' on stdin, or set {TOKEN_ENV}."
        )
    if len(raw) > MAX_HANDSHAKE_BYTES:
        raise HandshakeError("Startup handshake is too large")

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HandshakeError("Startup handshake is not valid JSON") from exc

    if not isinstance(payload, dict):
        raise HandshakeError("Startup handshake must be a JSON object")

    token = payload.get("token")
    data_dir = payload.get("data_dir")
    if not isinstance(token, str) or not isinstance(data_dir, str):
        raise HandshakeError("Startup handshake requires string fields 'token' and 'data_dir'")

    token = token.strip()
    data_dir = data_dir.strip()
    if not (MIN_TOKEN_LENGTH <= len(token) <= MAX_TOKEN_LENGTH):
        raise HandshakeError(
            f"Handshake token must be between {MIN_TOKEN_LENGTH} and {MAX_TOKEN_LENGTH} characters"
        )
    if not data_dir:
        raise HandshakeError("Handshake data_dir must not be empty")

    os.environ[TOKEN_ENV] = token
    os.environ[DATA_DIR_ENV] = data_dir
    try:
        settings = _build_settings()
    finally:
        os.environ.pop(TOKEN_ENV, None)
        os.environ.pop(DATA_DIR_ENV, None)

    return settings, True


def _wait_for_stdin_close(stop_event: threading.Event, poll_interval: float = 0.2) -> bool:
    """Block until the parent closes stdin or ``stop_event`` is set.

    Returns True when stdin reached end-of-file (parent gone), False when the
    watch was stopped because the backend is shutting down normally. This uses
    non-blocking OS polling instead of a thread stuck in ``sys.stdin.read`` so
    interpreter shutdown never deadlocks or crashes.
    """

    if os.name == "nt":
        import ctypes
        import msvcrt
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        peek_named_pipe = kernel32.PeekNamedPipe
        peek_named_pipe.argtypes = [
            wintypes.HANDLE,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.LPDWORD,
            wintypes.LPDWORD,
            wintypes.LPDWORD,
        ]
        peek_named_pipe.restype = wintypes.BOOL

        try:
            handle = msvcrt.get_osfhandle(sys.stdin.fileno())
        except (OSError, ValueError):
            return False

        available = wintypes.DWORD()
        while not stop_event.is_set():
            if not peek_named_pipe(handle, None, 0, None, ctypes.byref(available), None):
                # ERROR_BROKEN_PIPE (109) means Electron closed the pipe.
                return True
            stop_event.wait(poll_interval)
        return False

    import select

    try:
        fd = sys.stdin.fileno()
    except (OSError, ValueError):
        return False
    while not stop_event.is_set():
        try:
            readable, _, _ = select.select([fd], [], [], poll_interval)
            if readable and os.read(fd, 1) == b"":
                return True
        except (OSError, ValueError):
            return True
    return False


def _watch_parent_pipe(
    loop: asyncio.AbstractEventLoop,
    shutdown_event: asyncio.Event,
    stop_event: threading.Event,
) -> None:
    """Signal the backend to stop when Electron closes the stdin pipe."""

    if not _wait_for_stdin_close(stop_event):
        return
    try:
        loop.call_soon_threadsafe(shutdown_event.set)
    except RuntimeError:
        pass


class BackendServer(uvicorn.Server):
    """Uvicorn server with readiness events and parent-pipe supervision."""

    def __init__(
        self,
        config: uvicorn.Config,
        app: Any,
        port: int,
        *,
        watch_stdin: bool,
    ) -> None:
        super().__init__(config)
        self._app = app
        self._port = port
        self._watch_stdin = watch_stdin
        self._stop_watch = threading.Event()
        self._watch_thread: threading.Thread | None = None
        self._tasks: list[asyncio.Task[Any]] = []

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if not self.started:
            return

        shutdown_event = getattr(self._app.state, "shutdown_event", None)
        if shutdown_event is not None:
            self._tasks.append(asyncio.create_task(self._exit_when_requested(shutdown_event)))
            if self._watch_stdin:
                loop = asyncio.get_running_loop()
                self._watch_thread = threading.Thread(
                    target=_watch_parent_pipe,
                    args=(loop, shutdown_event, self._stop_watch),
                    name="telejoin-parent-watch",
                )
                self._watch_thread.start()

        emit_event(
            {
                "event": "ready",
                "port": self._port,
                "pid": os.getpid(),
                "version": __version__,
            }
        )

    def stop_parent_watch(self) -> None:
        """Stop the stdin watcher thread before the process exits."""

        self._stop_watch.set()
        thread = self._watch_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=5.0)

    async def _exit_when_requested(self, shutdown_event: asyncio.Event) -> None:
        await shutdown_event.wait()
        self.should_exit = True


def _create_loopback_socket() -> tuple[socket.socket, int]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((LOOPBACK_HOST, 0))
    except OSError:
        sock.close()
        raise
    return sock, int(sock.getsockname()[1])


def main() -> int:
    try:
        settings, watch_stdin = read_handshake()
    except HandshakeError as exc:
        sys.stderr.write(f"telejoin-backend: {exc}\n")
        sys.stderr.flush()
        return EXIT_CONFIG_ERROR

    try:
        app = create_app(settings)
        sock, port = _create_loopback_socket()
        config = uvicorn.Config(
            app,
            host=LOOPBACK_HOST,
            port=port,
            log_config=None,
            access_log=True,
            lifespan="on",
            server_header=False,
            date_header=False,
            proxy_headers=False,
            workers=1,
        )
        server = BackendServer(config, app, port, watch_stdin=watch_stdin)
        try:
            server.run(sockets=[sock])
        finally:
            server.stop_parent_watch()
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
        emit_event({"event": "startup_failed", "code": code})
        return code
    except Exception as exc:
        emit_event({"event": "startup_failed", "code": 1, "message": str(exc)})
        try:
            sys.stderr.write(f"telejoin-backend: fatal error: {exc}\n")
            sys.stderr.flush()
        except Exception:
            pass
        return 1
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
