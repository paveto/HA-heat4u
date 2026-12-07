"""Set up a Heat4U device from the Home Assistant UI."""

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_DEVICE_ID, CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .actions import BOOST_CONTROLS, TEMPERATURES
from .api import ApiError, Device, Heat4UClient
from .const import (
    BOOST_PRESET_TEMPERATURES,
    CONF_ACCOUNT_ID,
    CONF_HEATING_BOOST_MINUTES,
    CONF_HOLIDAY_DELTA,
    CONF_HOLIDAY_HOURS,
    CONF_REFRESH_TOKEN,
    DOMAIN,
)


class Heat4UConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Authenticate and choose a device during setup."""

    VERSION = 1

    def __init__(self) -> None:
        """Keep credentials in memory only while the flow runs."""
        self._devices: dict[str, Device] = {}
        self._account: dict[str, str] = {}

    async def _login(self, data: dict[str, Any]) -> None:
        client = Heat4UClient(async_get_clientsession(self.hass))
        email = data[CONF_EMAIL].strip()
        account_id = await client.login(email, data[CONF_PASSWORD])
        self._devices = await client.devices()
        assert client.refresh_token is not None
        self._account = {
            CONF_ACCOUNT_ID: account_id,
            CONF_EMAIL: email,
            CONF_REFRESH_TOKEN: client.refresh_token,
        }

    @staticmethod
    def _credential_schema(email: str = "") -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(CONF_EMAIL, default=email): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.EMAIL)
                ),
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )

    async def async_step_user(self, user_input=None):
        """Sign in with the Heat4U account."""
        errors = {}
        if user_input is not None:
            try:
                await self._login(user_input)
            except ApiError as err:
                errors["base"] = (
                    err.code if err.code == "invalid_auth" else "cannot_connect"
                )
            else:
                if not self._devices:
                    return self.async_abort(reason="no_devices")
                if len(self._devices) == 1:
                    return await self.async_step_device(
                        {CONF_DEVICE_ID: next(iter(self._devices))}
                    )
                return await self.async_step_device()
        return self.async_show_form(
            step_id="user",
            data_schema=self._credential_schema((user_input or {}).get(CONF_EMAIL, "")),
            errors=errors,
        )

    async def async_step_device(self, user_input=None):
        """Set up the selected device and guard against duplicate entries."""
        if user_input is not None:
            device_id = user_input[CONF_DEVICE_ID]
            await self.async_set_unique_id(device_id)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=self._devices[device_id].name,
                data={**self._account, CONF_DEVICE_ID: device_id},
            )
        return self.async_show_form(
            step_id="device",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICE_ID): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(
                                    value=device_id,
                                    label=f"{device.name} · {device_id}",
                                )
                                for device_id, device in self._devices.items()
                            ]
                        )
                    )
                }
            ),
        )

    async def async_step_reauth(self, entry_data):
        """Start renewal of an expired integration session."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        """Verify account identity and device access before replacing the token."""
        entry = self._get_reauth_entry()
        errors = {}
        if user_input is not None:
            try:
                await self._login(user_input)
            except ApiError as err:
                errors["base"] = (
                    err.code if err.code == "invalid_auth" else "cannot_connect"
                )
            else:
                if self._account[CONF_ACCOUNT_ID] != entry.data[CONF_ACCOUNT_ID]:
                    errors["base"] = "wrong_account"
                elif entry.data[CONF_DEVICE_ID] not in self._devices:
                    errors["base"] = "device_access_lost"
                else:
                    return self.async_update_reload_and_abort(
                        entry, data_updates=self._account
                    )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self._credential_schema(entry.data[CONF_EMAIL]),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Offer a relative holiday preset for dashboard and HomeKit buttons."""
        return Heat4UOptionsFlow()


class Heat4UOptionsFlow(config_entries.OptionsFlowWithReload):
    """Edit the default holiday duration and temperature setback."""

    async def async_step_init(self, user_input=None):
        """Store the holiday preset. Zero hours disables automatic start."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    **{
                        vol.Optional(
                            field,
                            description={"suggested_value": options[field]}
                            if field in options
                            else None,
                        ): vol.All(
                            vol.Coerce(float),
                            vol.Range(
                                min=TEMPERATURES[BOOST_CONTROLS[operation]][0],
                                max=TEMPERATURES[BOOST_CONTROLS[operation]][1],
                            ),
                        )
                        for operation, field in BOOST_PRESET_TEMPERATURES.items()
                    },
                    vol.Required(
                        CONF_HEATING_BOOST_MINUTES,
                        default=options.get(CONF_HEATING_BOOST_MINUTES, 240),
                    ): vol.In(list(range(15, 1441, 15))),
                    vol.Required(
                        CONF_HOLIDAY_HOURS, default=options.get(CONF_HOLIDAY_HOURS, 0)
                    ): vol.All(vol.Coerce(int), vol.Range(min=0, max=8760)),
                    vol.Required(
                        CONF_HOLIDAY_DELTA, default=options.get(CONF_HOLIDAY_DELTA, 3.0)
                    ): vol.All(vol.Coerce(float), vol.Range(min=0, max=15)),
                }
            ),
        )
