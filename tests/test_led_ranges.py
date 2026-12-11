"""Each entry plays its own LED range of one WLED frame."""

import asyncio

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import CONF_LED_OFFSET

from .conftest import ddp_port
from .test_bridge import ddp, ext, send_ddp
from .test_multi_entry import controllers, load_two, sender_port

__all__ = ["controllers"]

pytestmark = pytest.mark.usefixtures("socket_enabled")


async def per_entry(queue: asyncio.Queue[tuple[bytes, int]], *entries: MockConfigEntry) -> list[bytes]:
    """One datagram per entry from the controllers queue, in entry order."""
    by_port: dict[int, bytes] = {}
    for _ in entries:
        async with asyncio.timeout(1):
            data, port = await queue.get()
        by_port[port] = data
    return [by_port[sender_port(entry)] for entry in entries]


async def test_two_entries_play_their_own_slice_of_one_frame(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, controllers: asyncio.Queue[tuple[bytes, int]]
) -> None:
    """Offsets 0 and 10 on a 20-LED frame give each controller its own ten LEDs."""
    first, second = await load_two(hass, aioclient_mock, leds=10, options_b={CONF_LED_OFFSET: 10})
    colors = [(i, 0, 255 - i) for i in range(20)]
    await send_ddp(ddp_port(), ddp(*colors))
    assert await per_entry(controllers, first, second) == [ext(*enumerate(colors[:10])), ext(*enumerate(colors[10:]))]
    assert len(second.runtime_data.bridge._assembler._buffer) == 60
    for entry in (first, second):
        assert await hass.config_entries.async_unload(entry.entry_id)
