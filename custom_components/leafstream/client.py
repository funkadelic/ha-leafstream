"""HTTP client for the Nanoleaf controller's local API."""

import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Any, Final

import aiohttp

_LOGGER = logging.getLogger(__name__)

HTTP_PORT: Final = 16021
REQUEST_TIMEOUT: Final = 2.0
MAX_LED_COUNT: Final = 65535


class NanoleafError(Exception):
    """Base error for controller failures."""


class AuthError(NanoleafError):
    """The controller rejected the token."""


class ConnectError(NanoleafError):
    """The controller was unreachable or answered badly."""


class PairingError(ConnectError):
    """The controller answered 403; for a token request, it is not in pairing mode."""


@dataclass(frozen=True, slots=True)
class NanoleafInfo:
    """What `GET /` tells us about the controller."""

    model: str
    serial: str | None
    name: str | None
    firmware: str | None
    hardware: str | None
    has_panel_layout: bool


def _text(value: object) -> str | None:
    """A non-empty string, or None."""
    return value if isinstance(value, str) and value else None


_UNEXPECTED = "unexpected response from controller"


class NanoleafClient:
    """The controller calls the integration makes."""

    def __init__(self, session: aiohttp.ClientSession, host: str, token: str) -> None:
        """Keep the session and the token-bearing base URL private."""
        self._session = session
        self._failing = False  # the catch-all is mid-streak: warn once, then debug
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"  # IPv6 literal
        self._base = f"http://{host}:{HTTP_PORT}/api/v1/{token}"

    @classmethod
    async def request_token(cls, session: aiohttp.ClientSession, host: str) -> str:
        """Ask for a new token; the controller grants one only while it is in pairing mode."""
        body = await cls(session, host, "new")._request("POST", "", parse=True)
        token = body.get("auth_token") if isinstance(body, dict) else None
        # The token becomes part of every URL, so only a short run of plain letters and digits is believed.
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9]{1,128}", token):
            raise ConnectError(_UNEXPECTED) from None
        return token

    async def get_info(self) -> NanoleafInfo:
        """Read model, serial, name, firmware and hardware version."""
        body = await self._get("/")
        return NanoleafInfo(
            model=_text(body.get("model")) or "",
            serial=_text(body.get("serialNo")),
            name=_text(body.get("name")),
            firmware=_text(body.get("firmwareVersion")),
            hardware=_text(body.get("hardwareVersion")),
            has_panel_layout="panelLayout" in body,
        )

    async def get_length(self) -> int:
        """Read the LED count; only a real int in range is believed."""
        count = (await self._get("/length")).get("numLEDs")
        if type(count) is not int or not 0 <= count <= MAX_LED_COUNT:
            raise ConnectError(_UNEXPECTED) from None
        return count

    async def get_effect_select(self) -> str:
        """Read the selected effect name; empty while streaming (and in plain solid color)."""
        select = (await self._get("/effects/select")).get("select")
        if not isinstance(select, str):
            raise ConnectError(_UNEXPECTED) from None
        return select

    async def get_state(self) -> tuple[bool, str]:
        """Read state.on.value and state.colorMode from one `GET /`; `GET /state/on` wraps on differently."""
        body = await self._get("/")
        try:
            on, mode = body["state"]["on"]["value"], body["state"]["colorMode"]
        except KeyError, TypeError:
            on = mode = None  # raised below, outside the except, so nothing is chained
        if type(on) is not bool or not isinstance(mode, str):
            raise ConnectError(_UNEXPECTED) from None
        return on, mode

    async def enable_streaming(self) -> None:
        """Switch the controller to extControl v2 streaming."""
        await self._request(
            "PUT",
            "/effects",
            {"write": {"command": "display", "animType": "extControl", "extControlVersion": "v2"}},
        )

    async def _get(self, path: str) -> dict[str, Any]:
        """GET a path and return its JSON object."""
        body = await self._request("GET", path, parse=True)
        if not isinstance(body, dict):
            raise ConnectError(_UNEXPECTED) from None
        return body

    async def _request(self, method: str, path: str, body: dict[str, Any] | None = None, *, parse: bool = False) -> Any:
        """Send one request with fixed-message errors; the URL carries the token, so it is never logged or chained."""
        try:
            async with (
                asyncio.timeout(REQUEST_TIMEOUT),
                self._session.request(method, self._base + path, json=body, allow_redirects=False) as resp,
            ):
                if resp.status == 401:
                    raise AuthError("controller rejected the token") from None
                if not 200 <= resp.status < 300:
                    error_type = PairingError if resp.status == 403 else ConnectError
                    raise error_type(f"controller answered HTTP {resp.status}") from None
                result = await resp.json(content_type=None) if parse else None
        except NanoleafError:
            raise
        except TimeoutError, aiohttp.ClientError:
            error = ConnectError("controller unreachable")
        except Exception as err:  # anything else may also carry the URL, so only its type is logged
            _LOGGER.log(
                logging.DEBUG if self._failing else logging.WARNING, "Nanoleaf request failed with %s", type(err).__name__
            )
            self._failing = True
            error = ConnectError(_UNEXPECTED)
        else:
            self._failing = False
            return result
        # Raised outside the except so the original is not chained; `from None` alone keeps it in __context__.
        raise error from None
