"""Encrypted stores for the Telegram session string and API credentials."""

from __future__ import annotations

import json
from pathlib import Path

from app.services.session_crypto import ProtectedKeyStore, SealedFile, SecretStorageError


class SessionStore:
    """Stores the Telethon ``StringSession`` value in an encrypted file."""

    def __init__(self, path: Path, key_store: ProtectedKeyStore) -> None:
        self._file = SealedFile(path, key_store, purpose="telegram-session")

    @property
    def path(self) -> Path:
        return self._file.path

    def exists(self) -> bool:
        return self._file.exists()

    def load(self) -> str | None:
        payload = self._file.read()
        if payload is None:
            return None
        try:
            return payload.decode("utf-8")
        except UnicodeDecodeError as error:
            raise SecretStorageError("Stored Telegram session is not valid UTF-8") from error

    def save(self, session: str) -> None:
        self._file.write(session.encode("utf-8"))

    def delete(self) -> None:
        self._file.delete()


class CredentialsStore:
    """Stores the Telegram API ID and API hash in an encrypted JSON file."""

    def __init__(self, path: Path, key_store: ProtectedKeyStore) -> None:
        self._file = SealedFile(path, key_store, purpose="telegram-credentials")

    @property
    def path(self) -> Path:
        return self._file.path

    def exists(self) -> bool:
        return self._file.exists()

    def load(self) -> tuple[int, str] | None:
        payload = self._file.read()
        if payload is None:
            return None
        try:
            data = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise SecretStorageError("Stored Telegram credentials are corrupted") from error
        if not isinstance(data, dict):
            raise SecretStorageError("Stored Telegram credentials are corrupted")
        api_id = data.get("api_id")
        api_hash = data.get("api_hash")
        if not isinstance(api_id, int) or isinstance(api_id, bool) or api_id <= 0:
            raise SecretStorageError("Stored Telegram credentials are corrupted")
        if not isinstance(api_hash, str) or not api_hash:
            raise SecretStorageError("Stored Telegram credentials are corrupted")
        return api_id, api_hash

    def save(self, api_id: int, api_hash: str) -> None:
        payload = json.dumps({"api_id": int(api_id), "api_hash": api_hash}).encode("utf-8")
        self._file.write(payload)

    def delete(self) -> None:
        self._file.delete()
