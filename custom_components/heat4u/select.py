"""Select entities for operating mode, regulation mode, and AC fan speed."""

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .actions import MODES, mode_options, supported_on_device
from .entity import Heat4UControlEntity
from .runtime import Heat4UConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Heat4UConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add mode choices for the selected device."""
    mode = entry.runtime_data.actions.integration_mode
    async_add_entities(
        Heat4USelect(entry, operation)
        for operation in MODES
        if supported_on_device(operation, mode)
    )


class Heat4USelect(Heat4UControlEntity, SelectEntity):
    """Report a mode and let the user set it directly."""

    def __init__(self, entry: Heat4UConfigEntry, operation: str) -> None:
        super().__init__(entry, operation)
        self._attr_options = list(
            mode_options(operation, entry.runtime_data.actions.integration_mode)
        )

    @property
    def current_option(self) -> str | None:
        """Return the mode read from the device."""
        value = self.device_value
        return value if isinstance(value, str) else None

    async def async_select_option(self, option: str) -> None:
        """Send an explicit mode, including off when selected."""
        await self.async_run({"value": option})
