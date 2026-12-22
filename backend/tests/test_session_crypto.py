"""Tests for DPAPI-wrapped AES-GCM secret storage."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.services.session_crypto import (
    MAGIC,
    ProtectedKeyStore,
    SealedFile,
    SecretStorageError,
)
from app.services.telegram_storage import CredentialsStore, SessionStore

pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows DPAPI is required for protected local storage",
)


@pytest.fixture
def key_store(tmp_path: Path) -> ProtectedKeyStore:
    return ProtectedKeyStore(tmp_path / "config" / "session.key")


def test_key_is_dpapi_wrapped_and_reusable(key_store: ProtectedKeyStore) -> None:
    key = key_store.get_or_create()

    assert len(key) == 32
    assert key_store.path.is_file()
    wrapped = key_store.path.read_bytes()
    assert key not in wrapped
    assert len(wrapped) > len(key)

    reopened = ProtectedKeyStore(key_store.path)
    assert reopened.get() == key


def test_sealed_file_roundtrip_and_purpose_binding(
    tmp_path: Path, key_store: ProtectedKeyStore
) -> None:
    path = tmp_path / "sealed.bin"
    first = SealedFile(path, key_store, purpose="telegram-session")
    second = SealedFile(path, key_store, purpose="telegram-credentials")

    first.write(b"session-material")
    assert first.read() == b"session-material"
    assert path.read_bytes().startswith(MAGIC)

    with pytest.raises(SecretStorageError):
        second.read()


def test_sealed_file_rejects_tampering(tmp_path: Path, key_store: ProtectedKeyStore) -> None:
    path = tmp_path / "sealed.bin"
    sealed = SealedFile(path, key_store, purpose="telegram-session")
    sealed.write(b"session-material")

    payload = bytearray(path.read_bytes())
    payload[-1] ^= 0x01
    path.write_bytes(bytes(payload))

    with pytest.raises(SecretStorageError):
        sealed.read()


def test_missing_key_is_not_silently_replaced(tmp_path: Path, key_store: ProtectedKeyStore) -> None:
    path = tmp_path / "sealed.bin"
    sealed = SealedFile(path, key_store, purpose="telegram-session")
    sealed.write(b"session-material")
    key_store.path.unlink()

    # A fresh store simulates a new backend process: it must not generate a new
    # key over the top of the old encrypted file.
    reopened = SealedFile(path, ProtectedKeyStore(key_store.path), purpose="telegram-session")
    with pytest.raises(SecretStorageError):
        reopened.read()
    assert not key_store.path.exists()


def test_session_store_roundtrip_and_delete(tmp_path: Path, key_store: ProtectedKeyStore) -> None:
    store = SessionStore(tmp_path / "sessions" / "telegram.session.enc", key_store)

    assert store.load() is None
    assert store.exists() is False

    store.save("session-string")
    assert store.exists() is True
    assert store.load() == "session-string"

    store.delete()
    assert store.load() is None
    assert store.exists() is False


def test_credentials_store_roundtrip(tmp_path: Path, key_store: ProtectedKeyStore) -> None:
    store = CredentialsStore(tmp_path / "config" / "telegram_credentials.enc", key_store)

    assert store.load() is None
    store.save(12345, "0123456789abcdef0123456789abcdef")
    assert store.exists() is True
    assert store.load() == (12345, "0123456789abcdef0123456789abcdef")
    assert b"0123456789abcdef" not in store.path.read_bytes()

    store.delete()
    assert store.load() is None


def test_corrupted_credentials_are_reported(tmp_path: Path, key_store: ProtectedKeyStore) -> None:
    path = tmp_path / "config" / "telegram_credentials.enc"
    SealedFile(path, key_store, purpose="telegram-credentials").write(b"not json")

    with pytest.raises(SecretStorageError):
        CredentialsStore(path, key_store).load()


def test_writes_leave_no_temporary_files(tmp_path: Path, key_store: ProtectedKeyStore) -> None:
    path = tmp_path / "sealed.bin"
    sealed = SealedFile(path, key_store, purpose="telegram-session")
    sealed.write(b"one")
    sealed.write(b"two")

    leftovers = [item.name for item in tmp_path.iterdir() if item.name.endswith(".tmp")]
    assert leftovers == []
