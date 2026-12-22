"""Filesystem locations for backend resources (source checkout and frozen builds)."""

from __future__ import annotations

import sys
from pathlib import Path


def get_backend_root() -> Path:
    """Return the directory that contains backend resources.

    In development this is the ``backend`` directory. In a PyInstaller build it
    is the extraction directory (``sys._MEIPASS`` for one-file builds or the
    ``_internal`` directory for one-directory builds).
    """

    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent

    return Path(__file__).resolve().parents[1]


def get_migrations_dir() -> Path:
    """Return the directory that contains Alembic migration scripts."""

    return get_backend_root() / "migrations"
