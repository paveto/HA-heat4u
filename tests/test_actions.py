"""Regression tests for the Heat4U catalog and backend write parameters."""

import unittest
from datetime import timedelta

from homeassistant.util import dt as dt_util
from test_integration import control

from custom_components.heat4u.actions import AC_ACTIONS, OPERATIONS, plan_write
from custom_components.heat4u.api import ApiError


class TestActionCatalog(unittest.TestCase):
    """Exercise all action names and failure cases with observed device state."""

    def test_catalog_dispatch(self):
        setpoints = {
            "heatingSetpoint": "heatingSetpoint",
            "heatingCircuit2Setpoint": "heatingCircuit2Setpoint",
            "dhwSetpoint": "dhwSetpoint",
            "seasonEndTemp": "seasonEndTemp",
            "acSetpoint": "heatingSetpoint",
        }
        switches = [
            "silentMode",
            "winterSeasonEnabled",
            "hdoDisableDhwHeating",
            "hdoDisableHeating",
            "hdoDisableBivalence",
            "acQuickCooling",
            "acEcoMode",
            "acVerticalSwing",
            "acHorizontalSwing",
        ]
        controls = {key: control(number=20) for key in setpoints.values()}
        controls.update({key: control(boolean=True) for key in switches})
        controls.update(
            {
                "acFanSpeed": control(raw="medium"),
                "operationMode": control(raw="auto"),
                "regulationMode": control(raw="ekviterm"),
                "fireplaceMode": control(boolean=True),
                "holidayMode": control(boolean=True),
                "antiSepsisNow": control(boolean=False),
                "antiSepsisRunning": control(boolean=False),
            }
        )
        cases = {
            operation: ({"targetTemperature": 22}, f"/api/control/{key}", {"value": 22})
            for operation, key in setpoints.items()
        }
        cases.update(
            {
                key: ({"enabled": False}, f"/api/control/{key}", {"value": False})
                for key in switches
            }
        )
        cases.update(
            {
                "acFanSpeed": (
                    {"value": "low"},
                    "/api/control/acFanSpeed",
                    {"value": "low"},
                ),
                "operationMode": (
                    {"value": "cooling"},
                    "/api/control/operationMode",
                    {"value": "cooling"},
                ),
                "regulationMode": (
                    {"value": "standard"},
                    "/api/control/regulationMode",
                    {"value": "standard"},
                ),
                "acPower": (
                    {"mode": "toggle"},
                    "/api/control/acPower",
                    {"value": False},
                ),
                "powerOff": ({}, "/api/control/operationMode", {"value": "off"}),
                "fireplace": (
                    {"mode": "toggle"},
                    "/api/control/fireplaceMode",
                    {"value": False},
                ),
                "holiday": ({}, "/api/control/holidayMode", {"value": False}),
                "antiSepsis": ({}, "/api/control/antiSepsisNow", {"value": True}),
                "heatingBoost": (
                    {"targetTemperature": 22, "durationSeconds": 7200},
                    "/api/temporary-boost",
                    {
                        "kind": "heating",
                        "targetTemperature": 22,
                        "durationSeconds": 7200,
                    },
                ),
                "dhwBoost": (
                    {"targetTemperature": 23},
                    "/api/temporary-boost",
                    {"kind": "dhw", "targetTemperature": 23, "durationSeconds": 14400},
                ),
            }
        )
        self.assertEqual(cases.keys(), OPERATIONS)
        for operation, (params, path, body) in cases.items():
            with self.subTest(operation=operation):
                mode = "connectlife" if operation in AC_ACTIONS else "syswww"
                self.assertEqual(
                    plan_write(
                        operation,
                        params,
                        {"controls": controls, "integration_mode": mode},
                        {},
                    ),
                    (path, body),
                )

    def test_holiday_start_and_validation(self):
        snapshot = {"controls": {"holidayMode": control(boolean=False)}}
        with self.assertRaisesRegex(ApiError, "holiday_preset_required"):
            plan_write("holiday", {}, snapshot, {})
        end = dt_util.utcnow() + timedelta(days=2)
        path, data = plan_write(
            "holiday", {"enabled": True, "return_at": end, "delta_c": 2}, snapshot, {}
        )
        self.assertEqual(path, "/api/control/holidayMode")
        self.assertEqual(
            data, {"value": {"enabled": True, "returnAt": end.isoformat(), "deltaC": 2}}
        )

    def test_unavailable_ac_controls_and_boost_limit_are_rejected(self):
        with self.assertRaisesRegex(ApiError, "unavailable"):
            plan_write(
                "acVerticalSwing",
                {"enabled": True},
                {"controls": {}, "integration_mode": "connectlife"},
                {},
            )
        with self.assertRaisesRegex(ApiError, "boost_limit"):
            plan_write(
                "heatingBoost",
                {"durationSeconds": 7200, "targetTemperature": 27},
                {"controls": {"heatingSetpoint": control(number=20)}},
                {},
            )
