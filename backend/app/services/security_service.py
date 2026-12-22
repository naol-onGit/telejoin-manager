"""Per-launch local API token helpers.

Electron main generates the token for each launch and passes it to the backend
over the private stdin handshake. Every local API request must present it in
the ``X-TeleJoin-Token`` header. Tokens are compared in constant time and are
never logged or placed in URLs.
"""

from __future__ import annotations

import secrets

TOKEN_HEADER_NAME = "X-TeleJoin-Token"
TOKEN_BYTES = 48


def generate_token() -> str:
    """Return a new URL-safe random token suitable for one backend launch."""

    return secrets.token_urlsafe(TOKEN_BYTES)


def tokens_match(expected: str, provided: str | None) -> bool:
    """Compare tokens without leaking timing information."""

    if not expected or not provided:
        return False
    return secrets.compare_digest(
        expected.encode("utf-8"),
        provided.encode("utf-8"),
    )
