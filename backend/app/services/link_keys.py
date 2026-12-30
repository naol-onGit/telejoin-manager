"""Shared keyed-fingerprint and encrypted-link storage constants.

Queue items and collected links must use the same HMAC domain and encryption
purpose so links migrated from V1 stay deduplicated and decryptable after the
upgrade.
"""

from __future__ import annotations

import hashlib
import hmac

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models.collected_link import CollectedLink
from app.models.queue import QueueItem
from app.services.session_crypto import ProtectedKeyStore, SecretStorageError

INVITE_URL_PURPOSE = "queue-invite-url"
FINGERPRINT_DOMAIN = b"TeleJoinManager|v1|fingerprint|"


def link_fingerprint(canonical: str, key: bytes) -> str:
    """Return the keyed HMAC fingerprint for a canonical link identifier."""

    return hmac.new(
        key,
        FINGERPRINT_DOMAIN + canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


async def get_fingerprint_key(
    settings: Settings,
    key_store: ProtectedKeyStore,
    session: AsyncSession,
) -> bytes:
    """Return the HMAC key without ever replacing a missing key over data.

    The key is created lazily on the first protected write. If any queue item,
    collected link, session file, or encrypted credential already exists, a
    missing key file is treated as an error rather than silently generating a
    new key.
    """

    if key_store.exists():
        return key_store.get()
    existing_items = int(
        (await session.execute(select(func.count()).select_from(QueueItem))).scalar_one()
    )
    existing_links = int(
        (await session.execute(select(func.count()).select_from(CollectedLink))).scalar_one()
    )
    has_session_files = settings.sessions_dir.is_dir() and any(
        path.is_file() for path in settings.sessions_dir.rglob("*")
    )
    if (
        existing_items > 0
        or existing_links > 0
        or has_session_files
        or settings.telegram_credentials_path.exists()
    ):
        raise SecretStorageError("Protected key file is missing")
    return key_store.get_or_create()
