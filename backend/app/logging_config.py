"""Local structured logging with secret redaction.

Logs always go to stderr and a rotating file. stdout is reserved for the
JSON readiness events consumed by Electron main, so no log line can corrupt
that channel.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from collections.abc import Iterable
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FILE_NAME = "backend.log"
LOG_FILE_MAX_BYTES = 1_000_000
LOG_FILE_BACKUP_COUNT = 3
REDACTED = "[REDACTED]"
_HANDLER_MARKER = "_telejoin_handler"

# Third-party libraries log SQL statements with bound parameters (including
# public usernames), Telegram protocol details, and socket noise. Even at
# DEBUG these must never reach the application log, so they stay at WARNING.
QUIET_LOGGERS = (
    "aiosqlite",
    "asyncio",
    "h11",
    "httpcore",
    "httpx",
    "sqlalchemy.engine",
    "sqlalchemy.pool",
    "telethon",
)


# Defense in depth: even if a private invitation URL or invite hash is ever
# passed to a logger by mistake, its secret portion is removed before writing.
_INVITE_REDACTION_PATTERNS = (
    re.compile(
        r"(?i)\b(?:https?://)?(?:t\.me|telegram\.me|telegram\.dog)/(?:\+|joinchat/)[A-Za-z0-9_-]+"
    ),
    re.compile(r"(?i)\btg://join\?invite=[A-Za-z0-9_-]+"),
)


def _redact(text: str, secrets: tuple[str, ...]) -> str:
    for secret in secrets:
        text = text.replace(secret, REDACTED)
    for pattern in _INVITE_REDACTION_PATTERNS:
        text = pattern.sub(REDACTED, text)
    return text


class JsonLogFormatter(logging.Formatter):
    """Format a log record as one JSON object per line."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._secrets = tuple(secret for secret in secrets if secret)

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": _redact(record.getMessage(), self._secrets),
        }
        if record.exc_info:
            payload["exception"] = _redact(
                self.formatException(record.exc_info), self._secrets
            )
        if record.stack_info:
            payload["stack"] = _redact(
                self.formatStack(record.stack_info), self._secrets
            )
        return json.dumps(payload, ensure_ascii=False)


class TextLogFormatter(logging.Formatter):
    """Human-readable stderr formatter that also redacts known secrets."""

    def __init__(self, fmt: str | None = None, secrets: Iterable[str] = ()) -> None:
        super().__init__(fmt)
        self._secrets = tuple(secret for secret in secrets if secret)

    def format(self, record: logging.LogRecord) -> str:
        return _redact(super().format(record), self._secrets)


def reset_logging() -> None:
    """Remove and close handlers installed by configure_logging()."""

    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, _HANDLER_MARKER, False):
            root.removeHandler(handler)
            try:
                handler.close()
            except Exception:  # pragma: no cover - defensive cleanup
                pass


def configure_logging(
    log_dir: Path,
    level: str = "INFO",
    *,
    secrets: Iterable[str] = (),
    console: bool = True,
) -> logging.Logger:
    """Install rotating JSON file logging and optional stderr logging."""

    log_dir.mkdir(parents=True, exist_ok=True)
    secret_values = tuple(secret for secret in secrets if secret)

    reset_logging()

    root = logging.getLogger()
    root.setLevel(level.upper())
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)

    file_handler = RotatingFileHandler(
        log_dir / LOG_FILE_NAME,
        maxBytes=LOG_FILE_MAX_BYTES,
        backupCount=LOG_FILE_BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setFormatter(JsonLogFormatter(secrets=secret_values))
    setattr(file_handler, _HANDLER_MARKER, True)
    root.addHandler(file_handler)

    if console:
        console_handler = logging.StreamHandler(sys.stderr)
        console_handler.setFormatter(
            TextLogFormatter(
                "%(asctime)s %(levelname)s %(name)s: %(message)s",
                secrets=secret_values,
            )
        )
        setattr(console_handler, _HANDLER_MARKER, True)
        root.addHandler(console_handler)

    return logging.getLogger("telejoin")
