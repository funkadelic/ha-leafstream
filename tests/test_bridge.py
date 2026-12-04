"""End-to-end tests of the DDP in, extControl out data path over loopback UDP."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_PORT
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream import bridge
from custom_components.leafstream.udp import open_listener, open_sender

from .conftest import GOLDEN_DDP, GOLDEN_EXTCONTROL, LOCAL, add_entry, calls, port_of, register_controller

pytestmark = pytest.mark.usefixtures("socket_enabled")

NO_PUSH = bytes([0x40]) + GOLDEN_DDP[1:]


@pytest.fixture
async def receiver(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[asyncio.Queue[bytes]]:
    """A fake controller UDP port that the bridge's sender is pointed at."""
    queue: asyncio.Queue[bytes] = asyncio.Queue()
    endpoint = await open_listener(0, lambda data, addr: queue.put_nowait(data))
    monkeypatch.setattr(bridge, "NANOLEAF_UDP_PORT", port_of(endpoint))
    yield queue
    await endpoint.close()


async def send_ddp(port: int, *datagrams: bytes) -> None:
    """Send datagrams to the DDP port the way WLED would."""
    sender = await open_sender(LOCAL, port)
    for datagram in datagrams:
        sender.send(datagram)
    await sender.close()


async def load(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> MockConfigEntry:
    """Load an entry for a three-LED controller on loopback."""
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": 3})
    entry = add_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def arrives(queue: asyncio.Queue[bytes], wait: float = 1.0) -> bytes:
    """The next datagram at the fake controller, or TimeoutError."""
    async with asyncio.timeout(wait):
        return await queue.get()


async def test_ddp_frame_reaches_controller(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """A burst of push frames turns streaming on once and the newest frame goes out."""
    entry = await load(hass, aioclient_mock)

    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP, GOLDEN_DDP, GOLDEN_DDP)
    assert await arrives(receiver) == GOLDEN_EXTCONTROL
    await hass.async_block_till_done(wait_background_tasks=True)

    assert calls(aioclient_mock, "PUT", "/effects") == 1
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_non_push_datagram_sends_nothing(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """Without the push flag no frame is complete, so nothing is sent and streaming stays off."""
    entry = await load(hass, aioclient_mock)

    await send_ddp(entry.data[CONF_PORT], NO_PUSH)
    with pytest.raises(TimeoutError):
        await arrives(receiver, 0.2)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls(aioclient_mock, "PUT") == 0

    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    assert await arrives(receiver) == GOLDEN_EXTCONTROL
    assert await hass.config_entries.async_unload(entry.entry_id)
