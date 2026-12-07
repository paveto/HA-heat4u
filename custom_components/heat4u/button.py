"""Native Home Assistant button entities for the three Heat4U positions."""

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .actions import supported_on_device
from .const import BOOST_PRESET_TEMPERATURES, CONF_HEATING_BOOST_MINUTES, DOMAIN
from .entity import Heat4UControlEntity
from .runtime import Heat4UConfigEntry, action_errors


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Heat4UConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the existing slot buttons and explicit boost buttons."""
    mode = entry.runtime_data.actions.integration_mode
    entities: list[ButtonEntity] = [
        Heat4UButton(entry, position) for position in (1, 2, 3)
    ]
    entities.extend(
        Heat4UBoostButton(entry, operation)
        for operation in BOOST_PRESET_TEMPERATURES
        if supported_on_device(operation, mode)
    )
    async_add_entities(entities)


class Heat4UButton(ButtonEntity):
    """Trigger the action saved at this position in Heat4U."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: Heat4UConfigEntry, position: int) -> None:
        """Bind the button to a device and position."""
        self._entry = entry
        self._position = position
        device_id = entry.runtime_data.actions.device_id
        self._attr_unique_id = f"{device_id}_{position}"
        self._attr_translation_key = f"quick_action_{position}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)}, name=entry.title, manufacturer="Heat4U"
        )

    async def async_press(self) -> None:
        """Read the current slot and send the configured action."""
        async with action_errors(self.hass, self._entry):
            await self._entry.runtime_data.actions.run_button(
                self._position, self._entry.options
            )


class Heat4UBoostButton(Heat4UControlEntity, ButtonEntity):
    """Start a temporary boost using the integration's explicit preset."""

    @property
    def available(self) -> bool:
        """A boost needs both a controller setpoint and a configured preset."""
        return (
            super().available
            and BOOST_PRESET_TEMPERATURES[self.operation] in self._entry.options
        )

    async def async_press(self) -> None:
        """Start the configured boost with its preset target and duration."""
        options = self._entry.options
        temperature = options.get(BOOST_PRESET_TEMPERATURES[self.operation])
        parameters = {"targetTemperature": temperature}
        if self.operation == "heatingBoost":
            parameters["durationSeconds"] = (
                options.get(CONF_HEATING_BOOST_MINUTES, 240) * 60
            )
        await self.async_run(parameters)
