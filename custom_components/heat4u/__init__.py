"""Heat4U custom integration for Home Assistant."""

from homeassistant.const import CONF_DEVICE_ID, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .actions import DeviceActions
from .api import ApiError, Heat4UClient
from .const import CONF_REFRESH_TOKEN, DOMAIN
from .coordinator import ControlsCoordinator
from .runtime import Heat4UConfigEntry, Runtime
from .services import async_setup_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = (
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SWITCH,
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the Heat4U actions."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: Heat4UConfigEntry) -> bool:
    """Start an authenticated connection for the selected device."""
    client = Heat4UClient(async_get_clientsession(hass), entry.data[CONF_REFRESH_TOKEN])
    device_id = entry.data[CONF_DEVICE_ID]
    try:
        devices = await client.devices()
    except ApiError as err:
        if err.code == "reauth_required":
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key=err.code
            ) from err
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN, translation_key=err.code
        ) from err
    if device_id not in devices:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="device_access_lost"
        )
    actions = DeviceActions(client, device_id, devices[device_id].integration_mode)
    coordinator = ControlsCoordinator(hass, entry, actions)
    entry.runtime_data = Runtime(actions, coordinator)
    await coordinator.async_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: Heat4UConfigEntry) -> bool:
    """Unload this device's entities."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
