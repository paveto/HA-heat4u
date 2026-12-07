"""Home Assistant actions for slot-based and explicit Heat4U requests."""

from typing import cast

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_CONFIG_ENTRY_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .actions import OPERATIONS
from .const import DOMAIN
from .runtime import Heat4UConfigEntry, action_errors

RUN_BUTTON = vol.Schema(
    {
        vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required("button"): vol.All(vol.Coerce(int), vol.Range(min=1, max=3)),
        vol.Optional("confirm_off", default=False): cv.boolean,
    }
)
RUN_ACTION = vol.Schema(
    {
        vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required("operation"): vol.In(OPERATIONS),
        vol.Optional("enabled"): cv.boolean,
        vol.Optional("mode"): vol.In({"on", "off", "toggle"}),
        vol.Optional("value"): cv.string,
        vol.Optional("temperature"): vol.Coerce(float),
        vol.Optional("duration_minutes"): vol.All(
            vol.Coerce(int), vol.Range(min=15, max=1440)
        ),
        vol.Optional("return_at"): cv.datetime,
        vol.Optional("delta_c"): vol.All(vol.Coerce(float), vol.Range(min=0, max=15)),
    }
)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register actions once for all config entries."""

    def get_entry(call: ServiceCall) -> Heat4UConfigEntry:
        entry = hass.config_entries.async_get_entry(call.data[ATTR_CONFIG_ENTRY_ID])
        if (
            entry is None
            or entry.domain != DOMAIN
            or entry.state is not ConfigEntryState.LOADED
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="entry_unavailable"
            )
        return cast(Heat4UConfigEntry, entry)

    async def run_button(call: ServiceCall) -> None:
        entry = get_entry(call)
        async with action_errors(hass, entry):
            await entry.runtime_data.actions.run_button(
                call.data["button"], entry.options, confirm_off=call.data["confirm_off"]
            )

    async def run_action(call: ServiceCall) -> None:
        entry = get_entry(call)
        parameters = {
            field: call.data[field]
            for field in ("enabled", "mode", "value", "return_at", "delta_c")
            if field in call.data
        }
        if "temperature" in call.data:
            parameters["targetTemperature"] = call.data["temperature"]
        if "duration_minutes" in call.data:
            parameters["durationSeconds"] = call.data["duration_minutes"] * 60
        async with action_errors(hass, entry):
            await entry.runtime_data.actions.run_action(
                call.data["operation"], parameters, entry.options
            )

    hass.services.async_register(DOMAIN, "run_button", run_button, schema=RUN_BUTTON)
    hass.services.async_register(DOMAIN, "run_action", run_action, schema=RUN_ACTION)
