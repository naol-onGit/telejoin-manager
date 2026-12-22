"""Schemas for Telegram sign-in, account status, and logout."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class TelegramAccountInfo(BaseModel):
    telegram_user_id: int
    username: str | None = None
    display_name: str | None = None
    phone_masked: str | None = None
    connected_at: datetime | None = None
    last_verified_at: datetime | None = None


class TelegramAccountResponse(BaseModel):
    connected: bool
    account: TelegramAccountInfo | None = None
    credentials_saved: bool = False


class AuthStartRequest(BaseModel):
    """Start a phone sign-in.

    ``api_id`` and ``api_hash`` may be omitted after a successful sign-in; the
    backend then uses the encrypted credentials saved from the previous login.
    """

    model_config = ConfigDict(extra="forbid")

    api_id: int | None = Field(default=None, ge=1, le=2_147_483_647)
    api_hash: SecretStr | None = Field(default=None, max_length=256)
    phone: str = Field(min_length=1, max_length=64)


class AuthStartResponse(BaseModel):
    status: Literal["code_sent"] = "code_sent"
    phone_masked: str
    code_type: str | None = None
    timeout_seconds: int | None = None
    next_code_type: str | None = None


class AuthVerifyCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=16)


class AuthVerifyPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: SecretStr = Field(min_length=1, max_length=256)


class AuthVerifyResponse(BaseModel):
    status: Literal["connected", "password_required"]
    account: TelegramAccountInfo | None = None


class TelegramActionResponse(BaseModel):
    status: Literal["cancelled", "disconnected"]
