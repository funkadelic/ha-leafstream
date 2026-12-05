"""End-to-end tests of the DDP in, extControl out data path over loopback UDP."""

import asyncio
from collections.abc import AsyncIterator
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_PORT
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse
from yarl import URL

from custom_components.leafstream import bridge
from custom_components.leafstream.udp import open_listener, open_sender

from .conftest import GOLDEN_DDP, GOLDEN_EXTCONTROL, LOCAL, add_entry, base_url, calls, port_of, register_controller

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

    first, second = GOLDEN_DDP[:10] + b"\x01" * 9, GOLDEN_DDP[:10] + b"\x02" * 9
    await send_ddp(entry.data[CONF_PORT], first, first, second)

    def ext(value: int) -> bytes:
        return b"\x00\x03" + b"".join(i.to_bytes(2) + bytes([value] * 3) + b"\x00\x00\x00" for i in range(3))

    # The leading frame goes out at once; the pacer then keeps only the newest of the rest.
    assert await arrives(receiver) == ext(1)
    assert await arrives(receiver) == ext(2)
    await hass.async_block_till_done(wait_background_tasks=True)
    with pytest.raises(TimeoutError):
        await arrives(receiver, 0.2)

    assert calls(aioclient_mock, "PUT", "/effects") == 1
    assert await hass.config_entries.async_unload(entry.entry_id)


def ddp(*leds: tuple[int, int, int]) -> bytes:
    """A push DDP frame carrying one RGB triple per LED."""
    return GOLDEN_DDP[:8] + (3 * len(leds)).to_bytes(2) + bytes(c for led in leds for c in led)


def ext(*records: tuple[int, tuple[int, int, int]]) -> bytes:
    """The extControl datagram for (id, color) records."""
    return len(records).to_bytes(2) + b"".join(i.to_bytes(2) + bytes(rgb) + b"\x00\x00\x00" for i, rgb in records)


RED, GREEN, BLUE = (255, 0, 0), (0, 255, 0), (0, 0, 255)


async def test_changed_puck_goes_out_alone_between_keyframes(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a full frame only the changed puck is sent, and an identical frame sends nothing."""
    monkeypatch.setattr(bridge, "KEYFRAME_INTERVAL", 60)
    entry = await load(hass, aioclient_mock)
    port = entry.data[CONF_PORT]

    await send_ddp(port, ddp(RED, GREEN, BLUE))
    assert await arrives(receiver) == ext((0, RED), (1, GREEN), (2, BLUE))
    await send_ddp(port, ddp(RED, BLUE, BLUE))
    assert await arrives(receiver) == ext((1, BLUE))
    await send_ddp(port, ddp(RED, BLUE, BLUE))
    with pytest.raises(TimeoutError):
        await arrives(receiver, 0.2)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_zero_keyframe_interval_sends_every_frame_in_full(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the keyframe interval at 0 each send is the whole frame."""
    monkeypatch.setattr(bridge, "KEYFRAME_INTERVAL", 0)
    entry = await load(hass, aioclient_mock)
    port = entry.data[CONF_PORT]

    full = ext((0, RED), (1, GREEN), (2, BLUE))
    await send_ddp(port, ddp(RED, GREEN, BLUE))
    assert await arrives(receiver) == full
    await send_ddp(port, ddp(RED, GREEN, BLUE))
    assert await arrives(receiver) == full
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


async def test_silent_wled_makes_no_put(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """With no frame from WLED the lights are left alone: no PUT, no datagram."""
    entry = await load(hass, aioclient_mock)

    await hass.async_block_till_done(wait_background_tasks=True)
    with pytest.raises(TimeoutError):
        await arrives(receiver, 0.2)

    assert calls(aioclient_mock, "PUT") == 0
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_display_put_401_reloads_once_into_auth_failed(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """A revoked token stops the bridge, reloads once, and the reload's GET / ends in SETUP_ERROR."""
    entry = await load(hass, aioclient_mock)
    aioclient_mock.clear_requests()
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": 3}, root_status=401, effects_status=401)
    reloading = asyncio.Event()
    schedule = hass.config_entries.async_schedule_reload

    def spy(entry_id: str) -> None:
        reloading.set()
        schedule(entry_id)

    with patch.object(hass.config_entries, "async_schedule_reload", side_effect=spy) as reload_spy:
        await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
        async with asyncio.timeout(2):
            await reloading.wait()
        await hass.async_block_till_done(wait_background_tasks=True)

        assert entry.state is ConfigEntryState.SETUP_ERROR
        assert (reload_spy.call_count, calls(aioclient_mock, "PUT", "/effects"), calls(aioclient_mock, "GET", "/")) == (1, 1, 1)
        with pytest.raises(TimeoutError):
            await arrives(receiver, 0.1)

        await hass.async_block_till_done(wait_background_tasks=True)
        assert (reload_spy.call_count, calls(aioclient_mock, "PUT", "/effects"), calls(aioclient_mock, "GET", "/")) == (1, 1, 1)


async def test_unload_during_inflight_put_sends_nothing(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """Unloading while the display PUT is pending leaves no frame, timer or task behind."""
    started, release = asyncio.Event(), asyncio.Event()

    async def slow_put(method: str, url: URL, data: object) -> AiohttpClientMockResponse:
        started.set()
        await release.wait()
        return AiohttpClientMockResponse(method, url, status=204)

    aioclient_mock.put(f"{base_url(LOCAL)}/effects", side_effect=slow_put)
    entry = await load(hass, aioclient_mock)

    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    async with asyncio.timeout(2):
        await started.wait()
    assert await hass.config_entries.async_unload(entry.entry_id)
    release.set()
    await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.state is ConfigEntryState.NOT_LOADED
    with pytest.raises(TimeoutError):
        await arrives(receiver, 0.2)
