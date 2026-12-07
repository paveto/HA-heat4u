"""Read-only status for temporary Heat4U boosts."""

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .actions import supported_on_device
from .entity import Heat4UControlEntity
from .runtime import Heat4UConfigEntry

BOOST_KINDS = {"heatingBoost": "heating", "dhwBoost": "dhw"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Heat4UConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add observed boost status for heat pumps."""
    mode = entry.runtime_data.actions.integration_mode
    async_add_entities(
        Heat4UBoostStatus(entry, operation)
        for operation in BOOST_KINDS
        if supported_on_device(operation, mode)
    )


class Heat4UBoostStatus(Heat4UControlEntity, BinarySensorEntity):
    """Report a boost only while the runner and current setpoint agree."""

    def __init__(self, entry: Heat4UConfigEntry, operation: str) -> None:
        super().__init__(entry, operation)
        self._attr_translation_key = f"{operation}_status"
        self._attr_unique_id = f"{self.unique_id}_status"

    @property
    def available(self) -> bool:
        """A missing runner status is different from an inactive boost."""
        return super().available and self.is_on is not None

    @property
    def is_on(self) -> bool | None:
        """Indicate an active, unexpired boost with its target set."""
        boosts = (self.coordinator.data or {}).get("temporary_boosts")
        setpoint = self.device_value
        if not isinstance(boosts, dict) or type(setpoint) is not float:
            return None
        boost: Any = boosts.get(BOOST_KINDS[self.operation])
        if boost is None:
            return False
        if not isinstance(boost, dict):
            return None
        expires = boost.get("expiresAt")
        target = boost.get("boostTarget")
        expires = dt_util.parse_datetime(expires) if isinstance(expires, str) else None
        if expires is None or type(target) not in (int, float):
            return None
        return (
            dt_util.as_utc(expires) > dt_util.utcnow()
            and abs(setpoint - target) <= 0.15
        )
