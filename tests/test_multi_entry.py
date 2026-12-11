"""Two entries, one per controller, side by side on the one DDP listener."""

import asyncio
import socket
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_socket
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream import bridge
from custom_components.leafstream.udp import open_listener

from .conftest import LOCAL, LOCAL_2, SERIAL_2, add_entry, ddp_port, port_of, register_controller
from .test_bridge import BLUE, GREEN, RED, ddp, send_ddp

pytestmark = pytest.mark.usefixtures("socket_enabled")


@pytest.fixture
async def controllers(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[asyncio.Queue[tuple[bytes, int]]]:
    """A fake controller port both entries send to; each arrival carries its sender's port."""
    pytest_socket.socket_allow_hosts(["127.0.0.1", LOCAL_2])  # the plugin allows only 127.0.0.1
    queue: asyncio.Queue[tuple[bytes, int]] = asyncio.Queue()
    endpoint = await open_listener(0, lambda data, addr: queue.put_nowait((data, addr[1])))
    monkeypatch.setattr(bridge, "NANOLEAF_UDP_PORT", port_of(endpoint))
    yield queue
    await endpoint.close()


def add_two(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    *,
    options_a: dict[str, Any] | None = None,
    effects_a: int = 204,
) -> tuple[MockConfigEntry, MockConfigEntry]:
    """Add entries for three-LED controllers on 127.0.0.1 and 127.0.0.2."""
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": 3}, effects_status=effects_a)
    root_2 = {"model": "NL73K3", "serialNo": SERIAL_2, "name": "Test 2", "firmwareVersion": "1.0.0"}
    register_controller(aioclient_mock, LOCAL_2, root=root_2, length={"numLEDs": 3})
    first = add_entry(hass, LOCAL)
    second = add_entry(hass, LOCAL_2, unique_id=SERIAL_2)
    if options_a:
        hass.config_entries.async_update_entry(first, options=options_a)
    return first, second


async def load_two(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, **kwargs: Any
) -> tuple[MockConfigEntry, MockConfigEntry]:
    """Add both entries and set them up together, as HA does at startup."""
    first, second = add_two(hass, aioclient_mock, **kwargs)
    await hass.config_entries.async_setup(first.entry_id)  # sets up every entry of the domain
    await hass.async_block_till_done()
    assert first.state is ConfigEntryState.LOADED
    assert second.state is ConfigEntryState.LOADED
    return first, second


def sender_port(entry: MockConfigEntry) -> int:
    """The source port of an entry's extControl sender."""
    return port_of(entry.runtime_data.bridge._egress.endpoint)


async def arrivals(queue: asyncio.Queue[tuple[bytes, int]], n: int) -> list[int]:
    """The sorted sender ports of the next n datagrams at the controllers."""
    ports = []
    for _ in range(n):
        async with asyncio.timeout(1):
            ports.append((await queue.get())[1])
    return sorted(ports)


def bind_ddp_port() -> None:
    """Bind and release the DDP port; OSError while a listener holds it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("0.0.0.0", ddp_port()))


async def test_two_entries_share_one_listener_until_the_last_unloads(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, controllers: asyncio.Queue[tuple[bytes, int]]
) -> None:
    """One bind serves both entries, one frame reaches both controllers, and the last unload frees the port."""
    first, second = await load_two(hass, aioclient_mock)
    listener = first.runtime_data.bridge._listener
    assert listener is not None
    assert second.runtime_data.bridge._listener is listener
    assert port_of(listener) == ddp_port()

    await send_ddp(ddp_port(), ddp(RED, GREEN, BLUE))
    assert await arrivals(controllers, 2) == sorted([sender_port(first), sender_port(second)])

    assert await hass.config_entries.async_unload(first.entry_id)
    with pytest.raises(OSError):
        bind_ddp_port()
    assert await hass.config_entries.async_unload(second.entry_id)
    bind_ddp_port()
