"""Each entry plays its own LED range of one WLED frame."""

import asyncio
import logging

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import CONF_LED_OFFSET, CONF_MAX_FPS, CONF_TRANSITION

from .conftest import GOLDEN_DDP, GOLDEN_EXTCONTROL, ddp_port, until
from .test_bridge import RED, arrives, ddp, ext, load, receiver, send_ddp
from .test_multi_entry import controllers, load_two, sender_port

__all__ = ["controllers", "receiver"]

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


async def test_only_the_sole_entry_warns_about_a_longer_frame(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    controllers: asyncio.Queue[tuple[bytes, int]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Beside another entry a longer frame is normal and logs DEBUG; alone, it warns."""
    first, second = await load_two(hass, aioclient_mock, options_b={CONF_LED_OFFSET: 3})
    caplog.set_level(logging.DEBUG, logger="custom_components.leafstream.ddp")
    await send_ddp(ddp_port(), ddp(*[RED] * 6))
    await until(lambda: "this controller's range needs 3" in caplog.text)
    assert not [r for r in caplog.records if r.levelno == logging.WARNING and r.name.endswith(".ddp")]

    assert await hass.config_entries.async_remove(second.entry_id)
    await send_ddp(ddp_port(), ddp(*[RED] * 7))
    await until(lambda: "WLED sends 7 LEDs but the controller has 3: the difference is clipped" in caplog.text)
    assert await hass.config_entries.async_unload(first.entry_id)


async def test_an_entry_from_before_led_offsets_streams_as_before(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """An entry holding only the older options plays the golden frame and gains no offset key."""
    entry = await load(hass, aioclient_mock, options={CONF_MAX_FPS: 20, CONF_TRANSITION: 0})
    await send_ddp(ddp_port(), GOLDEN_DDP)
    assert await arrives(receiver) == GOLDEN_EXTCONTROL
    assert CONF_LED_OFFSET not in entry.options
    assert await hass.config_entries.async_unload(entry.entry_id)
