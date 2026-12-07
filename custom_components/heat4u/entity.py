"""Common state and action routing for Heat4U control entities."""

from collections.abc import Mapping
from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .actions import control_state
from .const import DOMAIN
from .coordinator import ControlsCoordinator
from .runtime import Heat4UConfigEntry, action_errors


class Heat4UControlEntity(CoordinatorEntity[ControlsCoordinator]):
    """Show reported state and send explicit requests through the shared client."""

    _attr_has_entity_name = True

    def __init__(self, entry: Heat4UConfigEntry, operation: str) -> None:
        super().__init__(entry.runtime_data.coordinator)
        self._entry = entry
        self.operation = operation
        device_id = entry.runtime_data.actions.device_id
        self._attr_unique_id = f"{device_id}_{operation}"
        self._attr_translation_key = operation
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)}, name=entry.title, manufacturer="Heat4U"
        )

    @property
    def device_value(self) -> bool | float | str | None:
        """Return the last observed value."""
        return control_state(self.operation, self.coordinator.data or {})

    @property
    def available(self) -> bool:
        """Treat missing or unreadable state as unavailable."""
        return super().available and self.device_value is not None

    async def async_run(self, parameters: Mapping[str, Any]) -> None:
        """Write through the same validated path as a direct HA action."""
        async with action_errors(self.hass, self._entry):
            await self._entry.runtime_data.actions.run_action(
                self.operation, parameters, self._entry.options
            )
