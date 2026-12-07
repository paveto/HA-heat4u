"""Shared config-entry types and error handling."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .actions import DeviceActions
from .api import ApiError
from .const import DOMAIN
from .coordinator import ControlsCoordinator


@dataclass(frozen=True)
class Runtime:
    """Actions and the shared observed state for a device."""

    actions: DeviceActions
    coordinator: ControlsCoordinator


type Heat4UConfigEntry = ConfigEntry[Runtime]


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
    else:
        await entry.runtime_data.coordinator.async_request_refresh()
