"""DPAPI-protected AES-256-GCM storage for local Telegram secrets.

The AES key lives in ``config/session.key`` wrapped with Windows DPAPI, so only
the same Windows user profile can unwrap it. Telegram session strings and API
credentials are encrypted with AES-256-GCM using that key. The on-disk format is
``b"TJENC1\\x00" + 12-byte nonce + ciphertext+tag``.

Files are written atomically and with user-only permissions where the platform
supports them. A missing or unreadable key never causes a new key to silently
replace the old one: reads fail with ``SecretStorageError`` instead.
"""

from __future__ import annotations

import base64
import binascii
import ctypes
import os
import sys
from ctypes import wintypes
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"TJENC1\x00"
KEY_BYTES = 32
NONCE_BYTES = 12
AAD_PREFIX = b"TeleJoinManager|v1|"
DPAPI_ENTROPY = b"TeleJoinManager/session-key/v1"
CRYPTPROTECT_UI_FORBIDDEN = 0x01


class SecretStorageError(RuntimeError):
    """Raised when protected local storage cannot be read or written."""


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _blob(payload: bytes) -> tuple[_DataBlob, ctypes.Array[ctypes.c_char]]:
    buffer = ctypes.create_string_buffer(payload, len(payload))
    return (
        _DataBlob(len(payload), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))),
        buffer,
    )


def _dpapi(data: bytes, *, protect: bool) -> bytes:
    """Wrap or unwrap bytes with the current Windows user's DPAPI key."""

    if sys.platform != "win32":
        raise SecretStorageError("Windows DPAPI is required to protect local secrets")

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    input_blob, input_buffer = _blob(data)
    entropy_blob, entropy_buffer = _blob(DPAPI_ENTROPY)
    output_blob = _DataBlob()

    try:
        if protect:
            ok = crypt32.CryptProtectData(
                ctypes.byref(input_blob),
                "TeleJoin Manager session key",
                ctypes.byref(entropy_blob),
                None,
                None,
                CRYPTPROTECT_UI_FORBIDDEN,
                ctypes.byref(output_blob),
            )
        else:
            ok = crypt32.CryptUnprotectData(
                ctypes.byref(input_blob),
                None,
                ctypes.byref(entropy_blob),
                None,
                None,
                CRYPTPROTECT_UI_FORBIDDEN,
                ctypes.byref(output_blob),
            )
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.string_at(output_blob.pbData, output_blob.cbData)
    except OSError as error:
        raise SecretStorageError(f"Windows DPAPI operation failed: {error}") from error
    finally:
        if output_blob.pbData:
            kernel32.LocalFree(ctypes.cast(output_blob.pbData, ctypes.c_void_p))
        del input_buffer, entropy_buffer


def _write_private(path: Path, data: bytes) -> None:
    """Write bytes atomically with user-only permissions where supported."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.urandom(8).hex()}.tmp")
    try:
        with temporary.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            # Windows uses ACLs from the user profile; chmod is best effort.
            pass
        os.replace(temporary, path)
    except OSError as error:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise SecretStorageError(f"Could not write protected file: {error}") from error


class ProtectedKeyStore:
    """Owns the DPAPI-wrapped AES-256 key used for all sealed files."""

    def __init__(self, key_path: Path) -> None:
        self._path = Path(key_path)
        self._cached: bytes | None = None

    @property
    def path(self) -> Path:
        return self._path

    def exists(self) -> bool:
        return self._path.is_file()

    def get(self) -> bytes:
        """Return the existing key, or raise if it is missing or unreadable."""

        if self._cached is not None:
            return self._cached
        if not self._path.is_file():
            raise SecretStorageError("Protected key file is missing")
        try:
            wrapped = self._path.read_bytes()
        except OSError as error:
            raise SecretStorageError(f"Could not read the protected key: {error}") from error
        key = _dpapi(wrapped, protect=False)
        if len(key) != KEY_BYTES:
            raise SecretStorageError("Protected key has an unexpected length")
        self._cached = key
        return key

    def get_or_create(self) -> bytes:
        """Return the key, creating and DPAPI-wrapping a new one if needed."""

        if self._cached is not None:
            return self._cached
        if self._path.is_file():
            return self.get()
        key = os.urandom(KEY_BYTES)
        _write_private(self._path, _dpapi(key, protect=True))
        self._cached = key
        return key

    def delete(self) -> None:
        self._cached = None
        try:
            self._path.unlink(missing_ok=True)
        except OSError as error:
            raise SecretStorageError(f"Could not delete the protected key: {error}") from error


def _aad(purpose: str) -> bytes:
    return AAD_PREFIX + purpose.encode("utf-8")


class SealedFile:
    """AES-256-GCM encrypted file bound to a purpose-specific AAD."""

    def __init__(self, path: Path, key_store: ProtectedKeyStore, *, purpose: str) -> None:
        self._path = Path(path)
        self._key_store = key_store
        self._aad = _aad(purpose)

    @property
    def path(self) -> Path:
        return self._path

    def exists(self) -> bool:
        return self._path.is_file()

    def write(self, plaintext: bytes) -> None:
        key = self._key_store.get_or_create()
        nonce = os.urandom(NONCE_BYTES)
        ciphertext = AESGCM(key).encrypt(nonce, plaintext, self._aad)
        _write_private(self._path, MAGIC + nonce + ciphertext)

    def read(self) -> bytes | None:
        if not self._path.is_file():
            return None
        try:
            payload = self._path.read_bytes()
        except OSError as error:
            raise SecretStorageError(f"Could not read protected file: {error}") from error
        if not payload.startswith(MAGIC) or len(payload) <= len(MAGIC) + NONCE_BYTES:
            raise SecretStorageError("Protected file has an invalid format")
        nonce = payload[len(MAGIC) : len(MAGIC) + NONCE_BYTES]
        ciphertext = payload[len(MAGIC) + NONCE_BYTES :]
        try:
            return AESGCM(self._key_store.get()).decrypt(nonce, ciphertext, self._aad)
        except InvalidTag as error:
            raise SecretStorageError(
                "Protected local data could not be decrypted (different Windows user or corrupted file)"
            ) from error

    def delete(self) -> None:
        try:
            self._path.unlink(missing_ok=True)
        except OSError as error:
            raise SecretStorageError(f"Could not delete protected file: {error}") from error


class SecretCipher:
    """Encrypt short secrets stored in SQLite text columns.

    The stored value is base64url of ``MAGIC + nonce + ciphertext/tag``. Like
    ``SealedFile``, each value is bound to a purpose through the AAD.
    """

    def __init__(self, key_store: ProtectedKeyStore) -> None:
        self._key_store = key_store

    def encrypt(self, plaintext: str, *, purpose: str) -> str:
        key = self._key_store.get_or_create()
        nonce = os.urandom(NONCE_BYTES)
        ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), _aad(purpose))
        return base64.urlsafe_b64encode(MAGIC + nonce + ciphertext).decode("ascii")

    def decrypt(self, token: str, *, purpose: str) -> str:
        try:
            payload = base64.urlsafe_b64decode(token.encode("ascii"))
        except (ValueError, binascii.Error, UnicodeEncodeError) as error:
            raise SecretStorageError("Protected value has an invalid encoding") from error
        if not payload.startswith(MAGIC) or len(payload) <= len(MAGIC) + NONCE_BYTES:
            raise SecretStorageError("Protected value has an invalid format")
        nonce = payload[len(MAGIC) : len(MAGIC) + NONCE_BYTES]
        ciphertext = payload[len(MAGIC) + NONCE_BYTES :]
        try:
            plaintext = AESGCM(self._key_store.get()).decrypt(nonce, ciphertext, _aad(purpose))
        except InvalidTag as error:
            raise SecretStorageError(
                "Protected local data could not be decrypted (different Windows user or corrupted file)"
            ) from error
        try:
            return plaintext.decode("utf-8")
        except UnicodeDecodeError as error:
            raise SecretStorageError("Protected value is not valid UTF-8") from error
