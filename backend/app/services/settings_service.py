"""Local application settings service.

Preferences live in the existing ``app_settings`` key/value table as JSON.
Only validated values from :class:`AppSettingsPayload` are persisted; missing
or unreadable rows fall back to safe defaults.
"""

from __future__ import annotations

import asyncio
import logging

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.app_setting import AppSetting
from app.schemas.settings import AppSettingsPayload

logger = logging.getLogger("telejoin.settings")

SETTINGS_KEY = "app_preferences"


class SettingsService:
    """Read and update local app preferences in SQLite."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._lock = asyncio.Lock()

    async def get_settings(self) -> AppSettingsPayload:
        async with self._lock:
            async with self._session_factory() as session:
                return await self._load(session)

    async def update_settings(self, payload: AppSettingsPayload) -> AppSettingsPayload:
        async with self._lock:
            async with self._session_factory() as session:
                row = await session.get(AppSetting, SETTINGS_KEY)
                encoded = payload.model_dump_json()
                if row is None:
                    session.add(
                        AppSetting(key=SETTINGS_KEY, value_json=encoded)
                    )
                else:
                    row.value_json = encoded
                await session.commit()
                logger.info("Application settings updated")
                return payload

    async def _load(self, session: AsyncSession) -> AppSettingsPayload:
        row = await session.get(AppSetting, SETTINGS_KEY)
        if row is None:
            return AppSettingsPayload()
        try:
            return AppSettingsPayload.model_validate_json(row.value_json)
        except (ValidationError, ValueError, TypeError):
            logger.warning("Stored application settings were invalid; using defaults")
            return AppSettingsPayload()
