"""Backend application configuration.

All configuration is local to the machine. Electron passes the data directory
through TELEJOIN_DATA_DIR and the per-launch API token over stdin or
TELEJOIN_TOKEN. No cloud credentials exist in this backend.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

APP_DIR_NAME = "TeleJoinManager"
MIN_TOKEN_LENGTH = 32
MAX_TOKEN_LENGTH = 512

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


def default_data_dir() -> Path:
    """Return the per-user application data directory.

    Windows uses %LOCALAPPDATA%\\TeleJoinManager. Non-Windows fallbacks exist
    only so the backend can be developed and tested on other platforms.
    """

    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        base = Path(local_app_data)
    elif os.name == "nt":
        base = Path.home() / "AppData" / "Local"
    else:
        base = Path.home() / ".local" / "share"

    return (base / APP_DIR_NAME).expanduser().resolve()


class Settings(BaseSettings):
    """Validated backend settings loaded from TELEJOIN_* environment variables.

    Command-line flags are intentionally absent: the backend always binds to
    loopback in run_backend.py, and the token is supplied securely by Electron.
    """

    model_config = SettingsConfigDict(
        env_prefix="TELEJOIN_",
        case_sensitive=False,
        extra="ignore",
    )

    token: SecretStr
    data_dir: Path = Field(default_factory=default_data_dir)
    log_level: LogLevel = "INFO"
    backup_keep: int = Field(default=5, ge=1, le=50)

    @field_validator("data_dir", mode="before")
    @classmethod
    def _resolve_data_dir(cls, value: object) -> Path:
        if value is None:
            return default_data_dir()
        if isinstance(value, str):
            if not value.strip():
                return default_data_dir()
            return Path(value.strip()).expanduser().resolve()
        if isinstance(value, Path):
            return value.expanduser().resolve()
        raise ValueError("TELEJOIN_DATA_DIR must be a filesystem path")

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @field_validator("token")
    @classmethod
    def _validate_token(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value().strip()
        if len(raw) < MIN_TOKEN_LENGTH:
            raise ValueError(
                f"TELEJOIN_TOKEN must be at least {MIN_TOKEN_LENGTH} characters"
            )
        if len(raw) > MAX_TOKEN_LENGTH:
            raise ValueError(
                f"TELEJOIN_TOKEN must be at most {MAX_TOKEN_LENGTH} characters"
            )
        if any(character.isspace() for character in raw):
            raise ValueError("TELEJOIN_TOKEN must not contain whitespace")
        return SecretStr(raw)

    @property
    def database_dir(self) -> Path:
        return self.data_dir / "database"

    @property
    def database_path(self) -> Path:
        return self.database_dir / "telejoin.db"

    @property
    def sessions_dir(self) -> Path:
        return self.data_dir / "sessions"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def config_dir(self) -> Path:
        return self.data_dir / "config"

    @property
    def session_key_path(self) -> Path:
        """DPAPI-wrapped AES key used for all encrypted local secrets."""

        return self.config_dir / "session.key"

    @property
    def telegram_session_path(self) -> Path:
        """Encrypted Telethon ``StringSession`` file."""

        return self.sessions_dir / "telegram.session.enc"

    @property
    def telegram_credentials_path(self) -> Path:
        """Encrypted Telegram API ID and API hash file."""

        return self.config_dir / "telegram_credentials.enc"

    def ensure_directories(self) -> None:
        """Create the runtime directory layout if it does not exist yet."""

        for directory in (
            self.data_dir,
            self.database_dir,
            self.sessions_dir,
            self.logs_dir,
            self.backups_dir,
            self.config_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)
