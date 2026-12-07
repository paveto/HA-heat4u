"""Integration smoke tests against Home Assistant and a local Heat4U API."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from aiohttp import ClientSession, web
from homeassistant import config_entries, loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.service import async_get_all_descriptions
from homeassistant.setup import async_setup_component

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
        self.assertTrue(await async_load_base_functionality(self.hass))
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
        if path == "/api/controls":
            if self.change_during_read:
                self.revision += 1
            return web.json_response(
                {
                    "ok": True,
                    "controls": {
                        "heatingSetpoint": control(number=20.0),
                        "operationMode": control(raw="auto"),
                        "holidayMode": control(boolean=False),
                    },
                }
            )
        if path.startswith("/api/control/") or path == "/api/temporary-boost":
            self.writes.append((path, await request.json()))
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
        buttons = sorted(self.hass.states.async_entity_ids("button"))
        self.assertEqual(len(buttons), 3)
        await self.hass.services.async_call(
            "button", "press", {"entity_id": buttons[0]}, blocking=True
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

    async def test_holiday_options_can_start_the_saved_button(self):
        entry = await self.add_device()
        with self.assertRaises(ServiceValidationError):
            await self.call("run_button", entry, button=3)
        options = await self.hass.config_entries.options.async_init(entry.entry_id)
        result = await self.hass.config_entries.options.async_configure(
            options["flow_id"], {"holiday_hours": 48, "holiday_delta_c": 2.5}
        )
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        await self.hass.async_block_till_done()
        await self.call("run_button", entry, button=3)
        path, data = self.writes[-1]
        self.assertEqual(path, "/api/control/holidayMode")
        self.assertTrue(data["value"]["enabled"])
        self.assertEqual(data["value"]["deltaC"], 2.5)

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
        entry.runtime_data.client._access_until = 0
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
