"""Temperature setpoint entities."""

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .actions import TEMPERATURES, supported_on_device
from .entity import Heat4UControlEntity
from .runtime import Heat4UConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Heat4UConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add editable setpoints for the selected device."""
    mode = entry.runtime_data.actions.integration_mode
    async_add_entities(
        Heat4UTemperature(entry, operation)
        for operation in TEMPERATURES
        if supported_on_device(operation, mode)
    )


class Heat4UTemperature(Heat4UControlEntity, NumberEntity):
    """Show and set a temperature with the Heat4U editor's range and step."""

    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_mode = NumberMode.BOX
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def __init__(self, entry: Heat4UConfigEntry, operation: str) -> None:
        super().__init__(entry, operation)
        (
            self._attr_native_min_value,
            self._attr_native_max_value,
            self._attr_native_step,
        ) = TEMPERATURES[operation]

    @property
    def native_value(self) -> float | None:
        """Return the current setpoint read from the device."""
        value = self.device_value
        return value if isinstance(value, float) else None

    async def async_set_native_value(self, value: float) -> None:
        """Set a temperature in degrees Celsius."""
        await self.async_run({"targetTemperature": value})
