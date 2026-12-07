"""Switches backed by the status reported by Heat4U."""

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .actions import SWITCHES, supported_on_device
from .entity import Heat4UControlEntity
from .runtime import Heat4UConfigEntry

SWITCH_OPERATIONS = SWITCHES | {"fireplace", "holiday", "antiSepsis", "acPower"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Heat4UConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the on/off operations applicable to this type of device."""
    mode = entry.runtime_data.actions.integration_mode
    async_add_entities(
        Heat4USwitch(entry, operation)
        for operation in sorted(SWITCH_OPERATIONS)
        if supported_on_device(operation, mode)
    )


class Heat4USwitch(Heat4UControlEntity, SwitchEntity):
    """Expose the actual toggle state and separate on/off writes."""

    @property
    def is_on(self) -> bool | None:
        """Return the last reported switch state."""
        value = self.device_value
        return value if isinstance(value, bool) else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the function."""
        await self._async_set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the function."""
        await self._async_set(False)

    async def _async_set(self, enabled: bool) -> None:
        if self.operation in {"fireplace", "acPower"}:
            await self.async_run({"mode": "on" if enabled else "off"})
        else:
            await self.async_run({"enabled": enabled})
