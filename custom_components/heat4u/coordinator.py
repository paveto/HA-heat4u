"""Share one observed control snapshot across all entities of a device."""

import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .actions import DeviceActions
from .api import ApiError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


class ControlsCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Refresh Heat4U controls at a shared interval."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, actions: DeviceActions
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(seconds=90),
            always_update=False,
        )
        self.actions = actions

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self.actions.read_status()
        except ApiError as err:
            if err.code == "reauth_required":
                raise ConfigEntryAuthFailed(
                    translation_domain=DOMAIN, translation_key=err.code
                ) from err
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key=err.code
            ) from err
