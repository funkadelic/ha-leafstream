"""HTTP client for the Nanoleaf controller's local API."""

import asyncio
from dataclasses import dataclass
from typing import Any, Final

import aiohttp

HTTP_PORT: Final = 16021
REQUEST_TIMEOUT: Final = 2.0


class NanoleafError(Exception):
    """Base error for controller failures."""


class AuthError(NanoleafError):
    """The controller rejected the token."""


class ConnectError(NanoleafError):
    """The controller was unreachable or answered badly."""


@dataclass(frozen=True, slots=True)
class NanoleafInfo:
    """What `GET /` tells us about the controller."""

    model: str
    serial: str | None
    name: str | None
    firmware: str | None
    has_panel_layout: bool


class NanoleafClient:
    """The three controller calls the integration makes."""

    def __init__(self, session: aiohttp.ClientSession, host: str, token: str) -> None:
        """Keep the session and the token-bearing base URL private."""
        self._session = session
        self._base = f"http://{host}:{HTTP_PORT}/api/v1/{token}"

    async def get_info(self) -> NanoleafInfo:
        """Read model, serial, name and firmware."""
        body = await self._request("GET", "/")
        return NanoleafInfo(
            model=body.get("model") or "",
            serial=body.get("serialNo"),
            name=body.get("name"),
            firmware=body.get("firmwareVersion") or None,
            has_panel_layout="panelLayout" in body,
        )

    async def get_length(self) -> int:
        """Read the LED count."""
        body = await self._request("GET", "/length")
        return int(body["numLEDs"])

    async def enable_streaming(self) -> None:
        """Switch the controller to extControl v2 streaming."""
        await self._request(
            "PUT",
            "/effects",
            {"write": {"command": "display", "animType": "extControl", "extControlVersion": "v2"}},
            parse=False,
        )

    async def _request(self, method: str, path: str, body: dict[str, Any] | None = None, *, parse: bool = True) -> Any:
        """Send one request; read the JSON reply unless `parse` is off."""
        async with asyncio.timeout(REQUEST_TIMEOUT), self._session.request(method, self._base + path, json=body) as resp:
            return await resp.json(content_type=None) if parse else None
