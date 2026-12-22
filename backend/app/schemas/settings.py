"""Schemas for local application preferences."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictBool


class AppSettingsPayload(BaseModel):
    """User-controlled local preferences stored in ``app_settings``."""

    model_config = ConfigDict(extra="forbid")

    theme: Literal["system", "dark", "light"] = "system"
    notifications_enabled: StrictBool = True
    notify_on_complete: StrictBool = True
    notify_on_attention: StrictBool = True
