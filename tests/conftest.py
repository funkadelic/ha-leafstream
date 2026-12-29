"""Shared fixtures and helpers."""

import asyncio
import json
import random
import socket
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream import const
from custom_components.leafstream.client import HTTP_PORT
from custom_components.leafstream.const import CONF_MAX_FPS, DOMAIN
from custom_components.leafstream.udp import UdpEndpoint

HOST = "192.0.2.10"
TOKEN = "test-token-0123456789"
LOCAL = "127.0.0.1"
LOCAL_2 = "127.0.0.2"
SERIAL = "S0000000000"
SERIAL_2 = "S0000000001"

# A WLED push packet for three LEDs (red, green, blue) and the extControl datagram it becomes.
GOLDEN_DDP = bytes.fromhex("41 01 0B 01 00 00 00 00 00 09 FF 00 00 00 FF 00 00 00 FF")
GOLDEN_EXTCONTROL = bytes.fromhex("00 03 00 00 FF 00 00 00 00 00 00 01 00 FF 00 00 00 00 00 02 00 00 FF 00 00 00")


def load_fixture(name: str) -> dict[str, Any]:
    """Read a redacted controller response from tests/fixtures."""
    return json.loads((Path(__file__).parent / "fixtures" / name).read_text())


def base_url(host: str = HOST, token: str = TOKEN) -> str:
    """The controller's API base URL for a token."""
    return f"http://{host}:{HTTP_PORT}/api/v1/{token}"


def register_controller(
    aioclient_mock: AiohttpClientMocker,
    host: str = HOST,
    *,
    root: dict[str, Any] | None = None,
    length: dict[str, Any] | None = None,
    root_status: int = 200,
    effects_status: int = 204,
    token: str = TOKEN,
) -> None:
    """Register GET /, GET /length and PUT /effects for a controller."""
    base = base_url(host, token)
    aioclient_mock.get(
        f"{base}/",
        status=root_status,
        json=root if root is not None else {"model": "NL73K3", "serialNo": SERIAL, "name": "Test", "firmwareVersion": "1.0.0"},
    )
    aioclient_mock.get(f"{base}/length", json=length if length is not None else {"numLEDs": 3})
    aioclient_mock.put(f"{base}/effects", status=effects_status)


@pytest.fixture
def mock_controller(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    """A controller answering with the recorded real responses."""
    for host in (HOST, LOCAL):
        register_controller(aioclient_mock, host, root=load_fixture("get_root.json"), length=load_fixture("get_length.json"))
    return aioclient_mock


async def pick(hass: HomeAssistant, result: Any, step: str) -> dict[str, Any]:
    """Choose a step from the token menu a config flow is showing."""
    assert result["step_id"] == "token_source"
    return dict(await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": step}))


def free_udp_port() -> int:
    """Find a UDP port that is free right now (needs the socket_enabled fixture).

    Picked below the ephemeral range, so no socket later bound to port 0 can be handed the same port.
    """
    while True:
        port = random.randint(20000, 32767)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            try:
                probe.bind(("0.0.0.0", port))
            except OSError:
                continue
            return port


@pytest.fixture(autouse=True)
def _free_ddp_port(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Socket tests listen on a free port, not the real 4048."""
    if "socket_enabled" in request.fixturenames:
        request.getfixturevalue("socket_enabled")
        monkeypatch.setattr(const, "DEFAULT_PORT", free_udp_port())


def ddp_port() -> int:
    """The port bridges listen on in this test."""
    return const.DEFAULT_PORT


def port_of(endpoint: UdpEndpoint) -> int:
    """The local port an endpoint is bound to."""
    return int(endpoint._transport.get_extra_info("sockname")[1])


def calls(aioclient_mock: AiohttpClientMocker, method: str, path: str = "") -> int:
    """Count recorded HTTP calls by method and path suffix."""
    return len([c for c in aioclient_mock.mock_calls if c[0] == method and str(c[1]).endswith(path)])


def add_entry(hass: HomeAssistant, host: str = LOCAL, *, enable_fps: bool = True, unique_id: str = SERIAL) -> MockConfigEntry:
    """Add an entry for the controller with unique_id; Frames per second is pre-enabled unless enable_fps is False."""
    data = {CONF_HOST: host, CONF_TOKEN: TOKEN, CONF_MAX_FPS: 20}
    entry = MockConfigEntry(domain=DOMAIN, data=data, unique_id=unique_id)
    entry.add_to_hass(hass)
    if enable_fps:
        er.async_get(hass).async_get_or_create("sensor", DOMAIN, f"{unique_id}_frames_per_second", config_entry=entry)
    return entry


async def until(condition: Callable[[], object]) -> None:
    """Wait for an asynchronous effect to land."""
    for _ in range(300):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the condition never held")


async def state_of(hass: HomeAssistant, entity_id: str, wanted: str) -> None:
    """Wait for a pushed state change to land."""
    await until(lambda: hass.states.get(entity_id).state == wanted)
    assert hass.states.get(entity_id).state == wanted
