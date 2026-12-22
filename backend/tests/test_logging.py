"""Tests for rotating JSON logging and secret redaction."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from app.logging_config import (
    LOG_FILE_NAME,
    REDACTED,
    configure_logging,
    reset_logging,
)

SECRET = "super-secret-token-value-0123456789abcdef"


def _read_records(log_dir: Path) -> list[dict[str, object]]:
    content = (log_dir / LOG_FILE_NAME).read_text(encoding="utf-8").strip()
    return [json.loads(line) for line in content.splitlines() if line]


def test_log_file_is_json_lines_and_redacts_secrets(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    configure_logging(log_dir, "DEBUG", secrets=[SECRET], console=False)
    try:
        logger = logging.getLogger("telejoin.test")
        logger.info("Connected with token=%s", SECRET)
        logger.warning("Token in url: http://127.0.0.1:1234/?token=%s", SECRET)
    finally:
        reset_logging()

    raw = (log_dir / LOG_FILE_NAME).read_text(encoding="utf-8")
    assert SECRET not in raw
    assert "token=" in raw

    records = _read_records(log_dir)
    assert len(records) == 2
    assert records[0]["level"] == "INFO"
    assert records[0]["logger"] == "telejoin.test"
    assert records[0]["message"] == f"Connected with token={REDACTED}"
    assert records[0]["timestamp"].endswith("+00:00")
    assert REDACTED in str(records[1]["message"])


def test_exception_text_is_redacted(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    configure_logging(log_dir, "DEBUG", secrets=[SECRET], console=False)
    try:
        logger = logging.getLogger("telejoin.test")
        try:
            raise RuntimeError(f"failed with {SECRET}")
        except RuntimeError:
            logger.exception("Operation failed")
    finally:
        reset_logging()

    raw = (log_dir / LOG_FILE_NAME).read_text(encoding="utf-8")
    assert SECRET not in raw
    records = _read_records(log_dir)
    assert "exception" in records[0]
    assert REDACTED in str(records[0]["exception"])
    assert "RuntimeError" in str(records[0]["exception"])


def test_private_invite_links_are_redacted_from_logs(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    invite_code = "AbCdEf123456"
    configure_logging(log_dir, "DEBUG", secrets=[SECRET], console=False)
    try:
        logger = logging.getLogger("telejoin.test")
        logger.warning(
            "Failed link https://t.me/+%s and https://t.me/joinchat/%s and tg://join?invite=%s",
            invite_code,
            invite_code,
            invite_code,
        )
    finally:
        reset_logging()

    raw = (log_dir / LOG_FILE_NAME).read_text(encoding="utf-8")
    assert invite_code not in raw
    assert "https://t.me/+" not in raw
    assert "joinchat/" not in raw
    assert "tg://join?invite=" not in raw
    records = _read_records(log_dir)
    assert records[0]["message"].count(REDACTED) == 3


def test_empty_secrets_are_ignored(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    configure_logging(log_dir, "INFO", secrets=["", SECRET], console=False)
    try:
        logging.getLogger("telejoin.test").info("hello")
    finally:
        reset_logging()

    records = _read_records(log_dir)
    assert records[0]["message"] == "hello"


def test_third_party_loggers_stay_quiet_at_debug(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    configure_logging(log_dir, "DEBUG", console=False)
    try:
        for name in ("aiosqlite", "sqlalchemy.engine", "telethon", "httpx"):
            logger = logging.getLogger(name)
            logger.debug("SELECT params ('https://t.me/alpha_group',)")
            logger.info("connection detail")
        logging.getLogger("telejoin.test").debug("application detail")
    finally:
        reset_logging()

    records = _read_records(log_dir)
    assert [record["message"] for record in records] == ["application detail"]


def test_reset_logging_removes_installed_handlers(tmp_path: Path) -> None:
    root = logging.getLogger()
    before = list(root.handlers)

    configure_logging(tmp_path / "logs", "INFO", console=False)
    assert len(root.handlers) == len(before) + 1

    reset_logging()
    assert root.handlers == before


def test_configure_logging_is_idempotent(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    root = logging.getLogger()
    before = list(root.handlers)

    configure_logging(log_dir, "INFO", console=False)
    configure_logging(log_dir, "INFO", console=False)

    try:
        assert len(root.handlers) == len(before) + 1
        logging.getLogger("telejoin.test").info("once")
    finally:
        reset_logging()

    records = _read_records(log_dir)
    assert len(records) == 1
