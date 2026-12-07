"""Integration smoke tests against Home Assistant and a local Heat4U API."""

import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from aiohttp import ClientSession, web
from homeassistant import config_entries, loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service import async_get_all_descriptions
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.heat4u import api

ROOT = Path(__file__).resolve().parents[1]
PUMP = "pump-1"
CREDENTIALS = {"email": "user@example.test", "password": "test-password"}


def control(*, boolean=None, number=None, raw=None):
    """Build the same envelope as the Heat4U controls endpoint."""
    return {"configured": True, "bool": boolean, "number": number, "raw": raw}


class TestHeat4U(unittest.IsolatedAsyncioTestCase):
    """Run config flows, native entities, and actions in Home Assistant."""

    async def asyncSetUp(self):
        self.target = 21.5
        self.revision = 1
        self.change_during_read = False
        self.reject_refresh = False
        self.write_status = 200
        self.writes = []
        self.controls_online = True
        self.runner_online = True
        self.silent_mode = False
        self.live_temperature = 20.0
        self.live_mode = "auto"
        self.boosts = {}
        server = web.Application()
        server.router.add_route("*", "/api/{path:.*}", self.respond)
        self.runner = web.AppRunner(server)
        await self.runner.setup()
        self.addAsyncCleanup(self.runner.cleanup)
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        session = await self.enterAsyncContext(ClientSession())
        self.enterContext(
            patch.object(
                api, "BASE_URL", f"http://127.0.0.1:{self.runner.addresses[0][1]}"
            )
        )
        self.enterContext(
            patch(
                "custom_components.heat4u.async_get_clientsession", return_value=session
            )
        )
        self.enterContext(
            patch(
                "custom_components.heat4u.config_flow.async_get_clientsession",
                return_value=session,
            )
        )

        config = TemporaryDirectory()
        self.addCleanup(config.cleanup)
        (Path(config.name) / "custom_components").symlink_to(ROOT / "custom_components")
        self.hass = HomeAssistant(config.name)
        self.hass.config_entries = config_entries.ConfigEntries(self.hass, {})
        loader.async_setup(self.hass)
        await async_load_base_functionality(self.hass)
        self.addAsyncCleanup(self.hass.async_stop, force=True)
        self.assertTrue(await async_setup_component(self.hass, "heat4u", {}))

    async def respond(self, request):
        path = request.path
        tokens = {"accessToken": "access-token", "refreshToken": "refresh-token"}
        if path == "/api/auth/login":
            data = await request.json()
            if data != CREDENTIALS:
                return web.json_response({"ok": False}, status=401)
            return web.json_response(
                {"ok": True, "user": {"id": "account"}, "tokens": tokens}
            )
        if path == "/api/auth/refresh":
            if self.reject_refresh or await request.json() != {
                "refreshToken": "refresh-token"
            }:
                return web.json_response({"ok": False}, status=401)
            return web.json_response({"ok": True, "tokens": tokens})
        if request.headers.get("Authorization") != "Bearer access-token":
            return web.json_response({"ok": False}, status=401)
        if path == "/api/devices/access":
            return web.json_response(
                {
                    "ok": True,
                    "rows": [
                        {
                            "deviceId": PUMP,
                            "role": "owner",
                            "config": {
                                "integrationMode": "syswww",
                                "metadata": {"name": "Pump"},
                            },
                        },
                        {"deviceId": "read-only", "role": "viewer"},
                        {
                            "deviceId": "pump-2",
                            "role": "editor",
                            "config": {
                                "integrationMode": "connectlife",
                                "metadata": {"name": "AC"},
                            },
                        },
                    ],
                }
            )
        if request.headers.get("X-Device-ID") != PUMP:
            return web.json_response({"ok": False}, status=403)
        if path == "/api/quick-actions":
            return web.json_response(
                {
                    "ok": True,
                    "version": 1,
                    "revision": str(self.revision),
                    "slots": [
                        {
                            "id": 1,
                            "kind": "heatingSetpoint",
                            "parameters": {"targetTemperature": self.target},
                        },
                        {"id": 2, "kind": "powerOff", "parameters": {}},
                        {"id": 3, "kind": "holiday", "parameters": {}},
                    ],
                }
            )
        if path == "/api/schedule/runner":
            return (
                web.json_response(
                    {"ok": True, "runner": {"temporaryBoosts": self.boosts}}
                )
                if self.runner_online
                else web.json_response({"ok": False}, status=503)
            )
        if path == "/api/controls":
            if not self.controls_online:
                return web.json_response({"ok": False}, status=503)
            if self.change_during_read:
                self.revision += 1
            return web.json_response(
                {
                    "ok": True,
                    "controls": {
                        "heatingSetpoint": control(number=self.live_temperature),
                        "operationMode": control(raw=self.live_mode),
                        "silentMode": control(boolean=self.silent_mode),
                        "holidayMode": control(boolean=False),
                    },
                }
            )
        if path.startswith("/api/control/") or path == "/api/temporary-boost":
            body = await request.json()
            self.writes.append((path, body))
            if self.write_status == 200 and path == "/api/control/heatingSetpoint":
                self.live_temperature = body["value"]
            if self.write_status == 200 and path == "/api/control/operationMode":
                self.live_mode = body["value"]
            return web.json_response(
                {"ok": self.write_status == 200}, status=self.write_status
            )
        return web.json_response({"ok": False}, status=404)

    async def add_device(self):
        """Create a config entry through the real integration forms."""
        form = await self.hass.config_entries.flow.async_init(
            "heat4u", context={"source": config_entries.SOURCE_USER}
        )
        self.assertEqual(form["step_id"], "user")
        invalid = await self.hass.config_entries.flow.async_configure(
            form["flow_id"], {**CREDENTIALS, "password": "incorrect"}
        )
        self.assertEqual(invalid["errors"], {"base": "invalid_auth"})
        form = await self.hass.config_entries.flow.async_configure(
            form["flow_id"], CREDENTIALS
        )
        self.assertEqual(form["step_id"], "device")
        created = await self.hass.config_entries.flow.async_configure(
            form["flow_id"], {"device_id": PUMP}
        )
        await self.hass.async_block_till_done()
        self.assertEqual(created["type"], FlowResultType.CREATE_ENTRY)
        entry = created["result"]
        self.assertEqual(entry.state, config_entries.ConfigEntryState.LOADED)
        self.assertNotIn("password", entry.data)
        self.assertEqual(entry.data["refresh_token"], "refresh-token")
        return entry

    async def call(self, service, entry, **data):
        await self.hass.services.async_call(
            "heat4u",
            service,
            {"config_entry_id": entry.entry_id, **data},
            blocking=True,
        )

    async def test_buttons_follow_current_profile_and_services_send_parameters(self):
        entry = await self.add_device()
        descriptions = await async_get_all_descriptions(self.hass)
        self.assertIn("operation", descriptions["heat4u"]["run_action"]["fields"])
        button = self.entity_id("button", "1")
        await self.hass.services.async_call(
            "button", "press", {"entity_id": button}, blocking=True
        )
        self.assertEqual(
            self.writes[-1], ("/api/control/heatingSetpoint", {"value": 21.5})
        )
        self.target = 22.1
        self.revision += 1
        await self.call("run_button", entry, button=1)
        self.assertEqual(
            self.writes[-1], ("/api/control/heatingSetpoint", {"value": 22.1})
        )
        await self.call(
            "run_action",
            entry,
            operation="heatingBoost",
            temperature=22,
            duration_minutes=120,
        )
        self.assertEqual(
            self.writes[-1],
            (
                "/api/temporary-boost",
                {
                    "kind": "heating",
                    "targetTemperature": 22,
                    "durationSeconds": 7200,
                },
            ),
        )
        with self.assertRaises(ServiceValidationError):
            await self.call("run_button", entry, button=2)
        await self.call("run_button", entry, button=2, confirm_off=True)
        self.assertEqual(
            self.writes[-1], ("/api/control/operationMode", {"value": "off"})
        )

    def entity_id(self, platform, control_id):
        """Look up the entity without depending on the HA display language."""
        entity_id = er.async_get(self.hass).async_get_entity_id(
            platform, "heat4u", f"{PUMP}_{control_id}"
        )
        self.assertIsNotNone(entity_id)
        return entity_id

    async def test_switch_uses_readback_and_recovers_from_offline_state(self):
        entry = await self.add_device()
        entity_id = self.entity_id("switch", "silentMode")
        self.assertEqual(self.hass.states.get(entity_id).state, "off")
        await self.hass.services.async_call(
            "switch", "turn_on", {"entity_id": entity_id}, blocking=True
        )
        self.assertEqual(self.writes[-1], ("/api/control/silentMode", {"value": True}))
        # Accepted command, but the simulated pump has not applied it yet.
        self.assertEqual(self.hass.states.get(entity_id).state, "off")
        self.silent_mode = True
        await entry.runtime_data.coordinator.async_refresh()
        self.assertEqual(self.hass.states.get(entity_id).state, "on")
        self.controls_online = False
        await entry.runtime_data.coordinator.async_refresh()
        self.assertEqual(self.hass.states.get(entity_id).state, "unavailable")
        self.silent_mode = False
        self.controls_online = True
        await entry.runtime_data.coordinator.async_refresh()
        self.assertEqual(self.hass.states.get(entity_id).state, "off")

    async def test_native_mode_temperature_and_boost_status_are_independent_of_slots(
        self,
    ):
        entry = await self.add_device()
        select_id = self.entity_id("select", "operationMode")
        number_id = self.entity_id("number", "heatingSetpoint")
        boost_id = self.entity_id("binary_sensor", "heatingBoost_status")
        self.assertEqual(self.hass.states.get(select_id).state, "auto")
        self.assertEqual(self.hass.states.get(boost_id).state, "off")
        await self.hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": select_id, "option": "heatpumponly"},
            blocking=True,
        )
        self.assertEqual(
            self.writes[-1], ("/api/control/operationMode", {"value": "heatpumponly"})
        )
        await self.hass.services.async_call(
            "number", "set_value", {"entity_id": number_id, "value": 21}, blocking=True
        )
        self.assertEqual(
            self.writes[-1], ("/api/control/heatingSetpoint", {"value": 21.0})
        )
        self.boosts["heating"] = {
            "boostTarget": 21.0,
            "expiresAt": (dt_util.utcnow() + timedelta(hours=2)).isoformat(),
        }
        await entry.runtime_data.coordinator.async_refresh()
        self.assertEqual(self.hass.states.get(select_id).state, "heatpumponly")
        self.assertEqual(float(self.hass.states.get(number_id).state), 21.0)
        self.assertEqual(self.hass.states.get(boost_id).state, "on")
        self.runner_online = False
        await entry.runtime_data.coordinator.async_refresh()
        self.assertEqual(self.hass.states.get(boost_id).state, "unavailable")
        self.assertEqual(float(self.hass.states.get(number_id).state), 21.0)

    async def test_holiday_options_can_start_the_saved_button(self):
        entry = await self.add_device()
        with self.assertRaises(ServiceValidationError):
            await self.call("run_button", entry, button=3)
        options = await self.hass.config_entries.options.async_init(entry.entry_id)
        result = await self.hass.config_entries.options.async_configure(
            options["flow_id"],
            {
                "holiday_hours": 48,
                "holiday_delta_c": 2.5,
                "heating_boost_temperature": 22.0,
                "heating_boost_minutes": 120,
            },
        )
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        await self.hass.async_block_till_done()
        await self.call("run_button", entry, button=3)
        path, data = self.writes[-1]
        self.assertEqual(path, "/api/control/holidayMode")
        self.assertTrue(data["value"]["enabled"])
        self.assertEqual(data["value"]["deltaC"], 2.5)
        boost = self.entity_id("button", "heatingBoost")
        await self.hass.services.async_call(
            "button", "press", {"entity_id": boost}, blocking=True
        )
        self.assertEqual(
            self.writes[-1],
            (
                "/api/temporary-boost",
                {
                    "kind": "heating",
                    "targetTemperature": 22,
                    "durationSeconds": 7200,
                },
            ),
        )

    async def test_profile_conflict_and_unknown_write_are_not_retried(self):
        entry = await self.add_device()
        self.change_during_read = True
        with self.assertRaises(ServiceValidationError):
            await self.call("run_button", entry, button=1)
        self.assertEqual(self.writes, [])
        self.change_during_read = False
        self.write_status = 503
        with self.assertRaises(HomeAssistantError):
            await self.call("run_button", entry, button=1)
        self.assertEqual(len(self.writes), 1)

    async def test_expired_session_starts_reauth(self):
        entry = await self.add_device()
        self.reject_refresh = True
        entry.runtime_data.actions.client._access_until = 0
        with self.assertRaises(HomeAssistantError):
            await self.call("run_button", entry, button=1)
        await self.hass.async_block_till_done()
        flows = list(
            entry.async_get_active_flows(self.hass, {config_entries.SOURCE_REAUTH})
        )
        self.assertEqual(len(flows), 1)
        self.reject_refresh = False
        result = await self.hass.config_entries.flow.async_configure(
            flows[0]["flow_id"], CREDENTIALS
        )
        await self.hass.async_block_till_done()
        self.assertEqual(result["reason"], "reauth_successful")
        self.assertEqual(entry.state, config_entries.ConfigEntryState.LOADED)
        self.assertEqual(self.writes, [])
