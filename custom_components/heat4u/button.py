"""Native Home Assistant button entities for the three Heat4U positions."""

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .runtime import Heat4UConfigEntry, action_errors


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Heat4UConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the three stable button positions for this device."""
    async_add_entities(Heat4UButton(entry, position) for position in (1, 2, 3))


class Heat4UButton(ButtonEntity):
    """Trigger the action saved at this position in Heat4U."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: Heat4UConfigEntry, position: int) -> None:
        """Bind the button to a device and position."""
        self._entry = entry
        self._position = position
        device_id = entry.runtime_data.device_id
        self._attr_unique_id = f"{device_id}_{position}"
        self._attr_translation_key = f"quick_action_{position}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)}, name=entry.title, manufacturer="Heat4U"
        )

    async def async_press(self) -> None:
        """Read the current slot and send the configured action."""
        async with action_errors(self.hass, self._entry):
            await self._entry.runtime_data.run_button(
                self._position, self._entry.options
            )
