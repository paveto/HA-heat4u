"""Translate quick-action profiles and explicit requests into Heat4U API calls."""

import asyncio
import math
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .api import ApiError, Heat4UClient
from .const import CONF_HOLIDAY_DELTA, CONF_HOLIDAY_HOURS

# Lower bound, upper bound and step used by the Heat4U quick-action editor.
TEMPERATURES = {
    "heatingSetpoint": (16, 28, 0.1),
    "heatingCircuit2Setpoint": (16, 28, 0.1),
    "dhwSetpoint": (20, 65, 0.1),
    "seasonEndTemp": (10, 25, 0.5),
    "acSetpoint": (16, 30, 1),
}
BOOST_CONTROLS = {"heatingBoost": "heatingSetpoint", "dhwBoost": "dhwSetpoint"}
SWITCHES = frozenset(
    {
        "silentMode",
        "winterSeasonEnabled",
        "hdoDisableDhwHeating",
        "hdoDisableHeating",
        "hdoDisableBivalence",
        "acQuickCooling",
        "acEcoMode",
        "acVerticalSwing",
        "acHorizontalSwing",
    }
)
MODES = {
    "operationMode": ("off", "auto", "heatpumponly", "bivalenceonly", "cooling"),
    "regulationMode": ("acondtherm", "ekviterm", "standard"),
    "acFanSpeed": ("auto", "low", "medium", "high", "turbo"),
}
AC_MODES = ("off", "auto", "heatpumponly", "cooling")
AC_ONLY = frozenset(
    {
        "acPower",
        "acSetpoint",
        "acFanSpeed",
        "acQuickCooling",
        "acEcoMode",
        "acVerticalSwing",
        "acHorizontalSwing",
    }
)
AC_ACTIONS = AC_ONLY | {"powerOff", "operationMode", "silentMode"}
DHW_ACTIONS = {"antiSepsis", "dhwBoost", "dhwSetpoint", "hdoDisableDhwHeating"}
OPERATIONS = (
    frozenset(TEMPERATURES)
    | frozenset(BOOST_CONTROLS)
    | SWITCHES
    | frozenset(MODES)
    | {"fireplace", "holiday", "antiSepsis", "powerOff", "acPower"}
)


def _control(controls: Mapping[str, Any], key: str) -> dict[str, Any]:
    value = controls.get(key)
    if not isinstance(value, dict) or value.get("configured") is not True:
        raise ApiError("unavailable")
    if all(value.get(field) is None for field in ("bool", "number", "raw")):
        raise ApiError("unavailable")
    return value


def _boolean(controls: Mapping[str, Any], key: str) -> bool:
    state = _control(controls, key).get("bool")
    if type(state) is not bool:
        raise ApiError("unavailable")
    return state


def _temperature(raw: Any, key: str) -> float:
    low, high, step = TEMPERATURES[key]
    if (
        type(raw) not in (int, float)
        or not math.isfinite(raw)
        or not low <= raw <= high
    ):
        raise ApiError("invalid_temperature")
    steps = (raw - low) / step
    if not math.isclose(steps, round(steps), abs_tol=0.000001):
        raise ApiError("invalid_temperature")
    return float(raw)


def _holiday_payload(
    parameters: Mapping[str, Any], options: Mapping[str, Any]
) -> dict[str, Any]:
    return_at = parameters.get("return_at")
    if return_at is None:
        hours = options.get(CONF_HOLIDAY_HOURS, 0)
        if not hours:
            raise ApiError("holiday_preset_required")
        return_at = dt_util.utcnow() + timedelta(hours=hours)
    if not isinstance(return_at, datetime):
        raise ApiError("invalid_holiday")
    return_at = dt_util.as_utc(return_at)
    delta = parameters.get("delta_c", options.get(CONF_HOLIDAY_DELTA, 3.0))
    if return_at <= dt_util.utcnow() or not 0 <= delta <= 15:
        raise ApiError("invalid_holiday")
    return {"enabled": True, "returnAt": return_at.isoformat(), "deltaC": delta}


def _ac_power(controls: Mapping[str, Any]) -> bool:
    state = _control(controls, "operationMode")
    reported = state.get("bool")
    if type(reported) is bool:
        return reported
    raw = str(state.get("raw") or "").strip().lower()
    if raw in (*AC_MODES, "heating", "drying", "dry", "fan"):
        return raw != "off"
    raise ApiError("unavailable")


def _switch_target(
    parameters: Mapping[str, Any], controls: Mapping[str, Any], key: str
) -> bool:
    mode = parameters.get("mode")
    if mode == "toggle":
        return not (
            _ac_power(controls) if key == "acPower" else _boolean(controls, key)
        )
    if mode not in ("on", "off"):
        raise ApiError("invalid_parameters")
    return mode == "on"


def _hygiene_action(
    parameters: Mapping[str, Any], controls: Mapping[str, Any]
) -> tuple[str, bool]:
    running = (controls.get("antiSepsisRunning") or {}).get("bool")
    if running is None:
        running = (controls.get("antiSepsisNow") or {}).get("bool")
    enabled = parameters.get("enabled", True)
    if type(enabled) is not bool:
        raise ApiError("invalid_parameters")
    if enabled and running is True:
        raise ApiError("hygiene_running")
    if not enabled and running is not True:
        raise ApiError("hygiene_not_running")
    return ("antiSepsisNow", True) if enabled else ("antiSepsisEnabled", False)


def _control_write(
    operation: str,
    parameters: Mapping[str, Any],
    controls: Mapping[str, Any],
    options: Mapping[str, Any],
    integration_mode: str,
) -> tuple[str, Any]:
    if operation in TEMPERATURES:
        return (
            "heatingSetpoint" if operation == "acSetpoint" else operation,
            _temperature(parameters.get("targetTemperature"), operation),
        )
    if operation in SWITCHES:
        enabled = parameters.get("enabled")
        if type(enabled) is not bool:
            raise ApiError("invalid_parameters")
        return operation, enabled
    if operation in MODES:
        modes = mode_options(operation, integration_mode)
        value = parameters.get("value")
        if not isinstance(value, str) or value not in modes:
            raise ApiError("invalid_parameters")
        return operation, value
    if operation == "powerOff":
        return "operationMode", "off"
    if operation in ("fireplace", "acPower"):
        key = "fireplaceMode" if operation == "fireplace" else operation
        if key == "fireplaceMode":
            _control(controls, "seasonEndTemp")
        return key, _switch_target(parameters, controls, key)
    if operation == "antiSepsis":
        return _hygiene_action(parameters, controls)
    if operation == "holiday":
        active = _boolean(controls, "holidayMode")
        enabled = parameters.get("enabled", not active)
        if type(enabled) is not bool:
            raise ApiError("invalid_parameters")
        if enabled and active:
            raise ApiError("holiday_already_active")
        return "holidayMode", _holiday_payload(
            parameters, options
        ) if enabled else False
    raise ApiError("unknown_operation")


def _boost_write(
    operation: str, parameters: Mapping[str, Any], controls: Mapping[str, Any]
) -> tuple[str, dict[str, Any]]:
    key = BOOST_CONTROLS[operation]
    current = _control(controls, key).get("number")
    target = _temperature(parameters.get("targetTemperature"), key)
    heating = operation == "heatingBoost"
    duration = parameters.get("durationSeconds") if heating else 14400
    if type(duration) is not int or not 900 <= duration <= 86400 or duration % 900:
        raise ApiError("invalid_duration")
    if type(current) not in (int, float) or not math.isfinite(current):
        raise ApiError("unavailable")
    if not -5.000001 <= target - current <= (5.000001 if heating else 15.000001):
        raise ApiError("boost_limit")
    return "/api/temporary-boost", {
        "kind": "heating" if heating else "dhw",
        "targetTemperature": target,
        "durationSeconds": duration,
    }


def supported_on_device(operation: str, integration_mode: str) -> bool:
    """Check whether the operation applies to the device type."""
    return (
        operation in AC_ACTIONS
        if integration_mode == "connectlife"
        else operation not in AC_ONLY
    )


def mode_options(operation: str, integration_mode: str) -> tuple[str, ...]:
    """Return mode choices in the same order as in Heat4U."""
    if operation == "operationMode" and integration_mode == "connectlife":
        return AC_MODES
    return MODES[operation]


def control_state(
    operation: str, snapshot: Mapping[str, Any]
) -> bool | float | str | None:
    """Return only a device-reported state for a supported operation."""
    controls = snapshot.get("controls")
    if not isinstance(controls, dict):
        return None
    if (
        operation in DHW_ACTIONS
        and (snapshot.get("capabilities") or {}).get("dhwInstalled") is False
    ):
        return None
    try:
        if operation == "acPower":
            return _ac_power(controls)
        if operation == "antiSepsis":
            # The start command is a pulse, not the current cycle state.
            return _boolean(controls, "antiSepsisRunning")
        key = {
            "fireplace": "fireplaceMode",
            "holiday": "holidayMode",
            "acSetpoint": "heatingSetpoint",
        }.get(operation, BOOST_CONTROLS.get(operation, operation))
        if operation in MODES:
            state = _control(controls, key)
            options = mode_options(operation, snapshot.get("integration_mode", ""))
            value = str(state.get("raw") or "").strip().lower()
            return value if value in options else None
        if operation in TEMPERATURES or operation in BOOST_CONTROLS:
            value = _control(controls, key).get("number")
            return (
                float(value)
                if type(value) in (int, float) and math.isfinite(value)
                else None
            )
        return _boolean(controls, key)
    except ApiError:
        return None


def plan_write(
    operation: str,
    parameters: Mapping[str, Any],
    snapshot: Mapping[str, Any],
    options: Mapping[str, Any],
) -> tuple[str, dict[str, Any]]:
    """Validate an action against a fresh snapshot and prepare its API request."""
    if operation not in OPERATIONS:
        raise ApiError("unknown_operation")
    controls = snapshot.get("controls")
    if not isinstance(controls, dict):
        raise ApiError("invalid_response")
    integration_mode = snapshot.get("integration_mode", "")
    if not supported_on_device(operation, integration_mode):
        raise ApiError("unavailable")
    if (
        operation in DHW_ACTIONS
        and (snapshot.get("capabilities") or {}).get("dhwInstalled") is False
    ):
        raise ApiError("unavailable")
    if operation in BOOST_CONTROLS:
        return _boost_write(operation, parameters, controls)
    key, value = _control_write(
        operation, parameters, controls, options, integration_mode
    )
    _control(controls, "operationMode" if key == "acPower" else key)
    return f"/api/control/{key}", {"value": value}


class DeviceActions:
    """Serialize actions on a single Heat4U device."""

    def __init__(
        self, client: Heat4UClient, device_id: str, integration_mode: str
    ) -> None:
        self.client = client
        self.device_id = device_id
        self.integration_mode = integration_mode
        self._lock = asyncio.Lock()

    async def _read_profile(self, button: int) -> tuple[str, dict[str, Any]]:
        profile = await self.client.read("/api/quick-actions", device_id=self.device_id)
        slots = profile.get("slots")
        revision = profile.get("revision")
        if (
            profile.get("version") != 1
            or not isinstance(slots, list)
            or not isinstance(revision, str)
        ):
            raise ApiError("invalid_profile")
        if len(slots) != 3 or any(not isinstance(slot, dict) for slot in slots):
            raise ApiError("invalid_profile")
        if sorted(slot["id"] for slot in slots if type(slot.get("id")) is int) != [
            1,
            2,
            3,
        ]:
            raise ApiError("invalid_profile")
        selected = next(slot for slot in slots if slot["id"] == button)
        if not isinstance(selected.get("kind"), str) or not isinstance(
            selected.get("parameters"), dict
        ):
            raise ApiError("invalid_profile")
        return revision, selected

    async def _read_controls(self, operation: str) -> dict[str, Any]:
        path = "/api/controls?refresh=1" if operation == "acPower" else "/api/controls"
        controls = await self.client.read(path, device_id=self.device_id)
        return {**controls, "integration_mode": self.integration_mode}

    async def read_status(self) -> dict[str, Any]:
        """Get a snapshot and boost status without interleaving with a write."""
        async with self._lock:
            snapshot = await self._read_controls("")
            if not isinstance(snapshot.get("controls"), dict):
                raise ApiError("invalid_response")
            if self.integration_mode != "connectlife":
                try:
                    state = await self.client.read(
                        "/api/schedule/runner", device_id=self.device_id
                    )
                except ApiError as err:
                    if err.code == "reauth_required":
                        raise
                else:
                    runner = state.get("runner")
                    if isinstance(runner, dict):
                        snapshot["temporary_boosts"] = runner.get("temporaryBoosts")
            return snapshot

    async def run_button(
        self,
        button: int,
        options: Mapping[str, Any],
        *,
        confirm_off: bool = False,
    ) -> None:
        """Execute the current action on one profile position."""
        async with self._lock:
            profile = await self._read_profile(button)
            _, slot = profile
            operation, parameters = slot["kind"], slot["parameters"]
            if not confirm_off and (
                operation == "powerOff"
                or (operation == "operationMode" and parameters.get("value") == "off")
            ):
                raise ApiError("confirm_off")
            snapshot = await self._read_controls(operation)
            path, body = plan_write(operation, parameters, snapshot, options)
            if await self._read_profile(button) != profile:
                raise ApiError("profile_changed")
            await self.client.write(path, self.device_id, body)

    async def run_action(
        self, operation: str, parameters: Mapping[str, Any], options: Mapping[str, Any]
    ) -> None:
        """Execute a named operation independently of the current profile."""
        async with self._lock:
            snapshot = await self._read_controls(operation)
            path, body = plan_write(operation, parameters, snapshot, options)
            await self.client.write(path, self.device_id, body)
