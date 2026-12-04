"""Shared fixtures and helpers."""

from typing import Any

from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.client import HTTP_PORT

HOST = "192.0.2.10"
TOKEN = "test-token-0123456789"


def base_url(host: str = HOST) -> str:
    """The controller's API base URL for the test token."""
    return f"http://{host}:{HTTP_PORT}/api/v1/{TOKEN}"


def register_controller(
    aioclient_mock: AiohttpClientMocker,
    host: str = HOST,
    *,
    root: dict[str, Any] | None = None,
    length: dict[str, Any] | None = None,
    root_status: int = 200,
    effects_status: int = 204,
) -> None:
    """Register GET /, GET /length and PUT /effects for a controller."""
    base = base_url(host)
    aioclient_mock.get(
        f"{base}/",
        status=root_status,
        json=root or {"model": "NL73K3", "serialNo": "S0000000000", "name": "Test", "firmwareVersion": "1.0.0"},
    )
    aioclient_mock.get(f"{base}/length", json=length or {"numLEDs": 3})
    aioclient_mock.put(f"{base}/effects", status=effects_status)
