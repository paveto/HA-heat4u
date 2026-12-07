"""Async client for the Heat4U mobile API."""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from time import monotonic
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

BASE_URL = "https://heat4u.cz"


class ApiError(Exception):
    """A failed request to Heat4U."""

    def __init__(self, code: str, *, status: int | None = None) -> None:
        """Keep a translated error key and the optional HTTP status."""
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class Device:
    """A paired device that this account can operate."""

    name: str
    integration_mode: str


class Heat4UClient:
    """Handle a Heat4U session and authenticated, device-scoped calls."""

    def __init__(
        self, session: ClientSession, refresh_token: str | None = None
    ) -> None:
        """Initialize the client with Home Assistant's shared HTTP session."""
        self._session = session
        self.refresh_token = refresh_token
        self._access_token: str | None = None
        self._access_until = 0.0
        self._auth_lock = asyncio.Lock()

    async def _request(
        self,
        path: str,
        *,
        body: Mapping[str, Any] | None = None,
        token: str | None = None,
        device_id: str | None = None,
        writes_device: bool = False,
    ) -> dict[str, Any]:
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if device_id:
            headers["X-Device-ID"] = device_id
        try:
            async with self._session.request(
                "POST" if body is not None else "GET",
                BASE_URL + path,
                headers=headers,
                json=body,
                timeout=ClientTimeout(total=50 if writes_device else 30),
                allow_redirects=False,
            ) as response:
                status = response.status
                if status < 200 or status >= 300:
                    if status == 408 or status >= 500:
                        raise ApiError(
                            "unknown_result" if writes_device else "cannot_connect",
                            status=status,
                        )
                    raise ApiError("request_rejected", status=status)
                data = await response.json(content_type=None)
        except (ClientError, TimeoutError, ValueError) as err:
            raise ApiError(
                "unknown_result" if writes_device else "cannot_connect"
            ) from err

        if not isinstance(data, dict) or data.get("ok") is not True:
            raise ApiError("unknown_result" if writes_device else "invalid_response")
        if writes_device and data.get("outcome") == "unknown":
            raise ApiError("unknown_result")
        return data

    def _apply_tokens(self, response: dict[str, Any]) -> None:
        tokens = response.get("tokens")
        if not isinstance(tokens, dict):
            raise ApiError("invalid_response")
        access_token, refresh_token = (
            tokens.get("accessToken"),
            tokens.get("refreshToken"),
        )
        if not isinstance(access_token, str) or not access_token:
            raise ApiError("invalid_response")
        if not isinstance(refresh_token, str) or not refresh_token:
            raise ApiError("invalid_response")
        self.refresh_token = refresh_token
        self._access_token = access_token
        self._access_until = monotonic() + 60

    async def login(self, email: str, password: str) -> str:
        """Start a session and return the account ID."""
        try:
            response = await self._request(
                "/api/auth/login", body={"email": email, "password": password}
            )
        except ApiError as err:
            if err.status in (401, 403):
                raise ApiError("invalid_auth") from err
            raise
        self._apply_tokens(response)
        user = response.get("user")
        account_id = user.get("id") if isinstance(user, dict) else None
        if not isinstance(account_id, str) or not account_id:
            raise ApiError("invalid_response")
        return account_id

    async def access_token(self) -> str:
        """Reuse a recent access token or refresh the session."""
        async with self._auth_lock:
            if self._access_token is not None and monotonic() < self._access_until:
                return self._access_token
            if not self.refresh_token:
                raise ApiError("reauth_required")
            try:
                response = await self._request(
                    "/api/auth/refresh", body={"refreshToken": self.refresh_token}
                )
            except ApiError as err:
                if err.status in (401, 403):
                    raise ApiError("reauth_required") from err
                raise
            self._apply_tokens(response)
            assert self._access_token is not None
            return self._access_token

    async def read(self, path: str, *, device_id: str | None = None) -> dict[str, Any]:
        """Retry an unauthorized read once with a newly refreshed access token."""
        token = await self.access_token()
        try:
            return await self._request(path, token=token, device_id=device_id)
        except ApiError as err:
            if err.status != 401:
                raise
        if self._access_token == token:
            self._access_until = 0
        return await self._request(
            path, token=await self.access_token(), device_id=device_id
        )

    async def write(
        self, path: str, device_id: str, body: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Send a physical write once and report an unconfirmed outcome."""
        token = await self.access_token()
        try:
            return await self._request(
                path, body=body, token=token, device_id=device_id, writes_device=True
            )
        except ApiError as err:
            if err.status == 401 and self._access_token == token:
                self._access_until = 0
            raise

    async def devices(self) -> dict[str, Device]:
        """List paired devices that the account is allowed to operate."""
        data = await self.read("/api/devices/access")
        rows = data.get("rows")
        if not isinstance(rows, list):
            raise ApiError("invalid_response")
        devices = {}
        for row in rows:
            if not isinstance(row, dict) or row.get("role") not in ("owner", "editor"):
                continue
            device_id = row.get("deviceId")
            if (
                not isinstance(device_id, str)
                or not device_id
                or device_id == "default"
            ):
                continue
            config = row.get("config")
            config = config if isinstance(config, dict) else {}
            metadata = config.get("metadata")
            metadata = metadata if isinstance(metadata, dict) else {}
            name = metadata.get("name")
            mode = config.get("integrationMode")
            devices[device_id] = Device(
                name=name if isinstance(name, str) and name else device_id,
                integration_mode=mode if isinstance(mode, str) else "",
            )
        return devices
