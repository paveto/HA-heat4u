"""Shared config-entry types and error handling."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .actions import DeviceActions
from .api import ApiError
from .const import DOMAIN

type Heat4UConfigEntry = ConfigEntry[DeviceActions]


@asynccontextmanager
async def action_errors(
    hass: HomeAssistant, entry: Heat4UConfigEntry
) -> AsyncIterator[None]:
    """Translate operational errors and start reauth on refresh-token rejection."""
    try:
        yield
    except ApiError as err:
        if err.code == "reauth_required":
            entry.async_start_reauth(hass)
        error_class = (
            HomeAssistantError
            if err.code in {"cannot_connect", "reauth_required", "unknown_result"}
            else ServiceValidationError
        )
        raise error_class(translation_domain=DOMAIN, translation_key=err.code) from err
