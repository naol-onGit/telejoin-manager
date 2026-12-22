"""Small ASGI middleware helpers for the loopback API.

The backend is only reachable on loopback with a per-launch token, but a
bounded request body and explicit security headers are cheap defense in depth.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

MAX_REQUEST_BODY_BYTES = 1_048_576  # 1 MiB; the largest valid batch is 120k chars.

Scope = dict[str, Any]
Message = dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


async def _send_json_error(
    send: Send,
    status: int,
    detail: str,
) -> None:
    import json

    body = json.dumps({"detail": detail}).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class RequestBodyLimitMiddleware:
    """Reject requests whose body exceeds ``max_bytes``.

    Both declared ``Content-Length`` and streamed chunked bodies are checked.
    The body is buffered only up to the limit, so an oversized request cannot
    force the backend to read it all into memory.
    """

    def __init__(self, app: ASGIApp, max_bytes: int = MAX_REQUEST_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        headers = scope.get("headers") or []
        for raw_name, raw_value in headers:
            if raw_name.lower() != b"content-length":
                continue
            try:
                declared = int(raw_value.decode("ascii").strip())
            except (UnicodeDecodeError, ValueError):
                await _send_json_error(send, 400, "Invalid Content-Length header")
                return
            if declared < 0:
                await _send_json_error(send, 400, "Invalid Content-Length header")
                return
            if declared > self.max_bytes:
                await _send_json_error(send, 413, "Request body is too large")
                return

        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            message_type = message.get("type")
            if message_type == "http.disconnect":
                return
            if message_type != "http.request":
                continue
            chunk = message.get("body", b"") or b""
            total += len(chunk)
            if total > self.max_bytes:
                await _send_json_error(send, 413, "Request body is too large")
                return
            if chunk:
                chunks.append(chunk)
            if not message.get("more_body", False):
                break

        body = b"".join(chunks)
        body_delivered = False

        async def replay_receive() -> Message:
            nonlocal body_delivered
            if not body_delivered:
                body_delivered = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        await self.app(scope, replay_receive, send)
