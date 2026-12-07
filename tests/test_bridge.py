"""End-to-end tests of the DDP in, extControl out data path over loopback UDP."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import Mock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_PORT
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse
from yarl import URL

from custom_components.leafstream import bridge, egress, settings
from custom_components.leafstream.const import CONF_GAMMA, CONF_MAX_FPS, CONF_SOURCE_IP, CONF_TRANSITION, MAX_FPS_MAX
from custom_components.leafstream.udp import open_listener, open_sender
from custom_components.leafstream.watcher import Verdict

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


async def load(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    max_fps: int = 20,
    options: dict[str, Any] | None = None,
    **extra: int,
) -> MockConfigEntry:
    """Load an entry for a three-LED controller on loopback; extra keys go into the entry data."""
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": 3})
    entry = add_entry(hass)
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_MAX_FPS: max_fps, **extra}, options=options or {})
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


def ext(*records: tuple[int, tuple[int, int, int]], transition: int = 0) -> bytes:
    """The extControl datagram for (id, color) records."""
    tail = b"\x00" + transition.to_bytes(2)
    return len(records).to_bytes(2) + b"".join(i.to_bytes(2) + bytes(rgb) + tail for i, rgb in records)


RED, GREEN, BLUE = (255, 0, 0), (0, 255, 0), (0, 0, 255)


async def test_stored_transition_is_in_every_record(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """The entry's transition goes out in each record."""
    entry = await load(hass, aioclient_mock, **{CONF_TRANSITION: 2})
    await send_ddp(entry.data[CONF_PORT], ddp(RED, GREEN, BLUE))
    assert await arrives(receiver) == ext((0, RED), (1, GREEN), (2, BLUE), transition=2)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_entry_without_transition_uses_the_default(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An entry stored before the setting existed streams with the default transition."""
    monkeypatch.setattr(settings, "DEFAULT_TRANSITION", 3)
    entry = await load(hass, aioclient_mock)
    assert CONF_TRANSITION not in entry.data
    await send_ddp(entry.data[CONF_PORT], ddp(RED, GREEN, BLUE))
    assert await arrives(receiver) == ext((0, RED), (1, GREEN), (2, BLUE), transition=3)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_stored_max_fps_above_the_ceiling_is_clamped(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """An entry stored before the measured ceiling cannot stream faster than it."""
    entry = await load(hass, aioclient_mock, max_fps=1000)
    assert entry.runtime_data.bridge._pacer._interval == 1 / MAX_FPS_MAX
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_changed_puck_goes_out_alone_between_keyframes(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a full frame only the changed puck is sent, and an identical frame sends nothing."""
    monkeypatch.setattr(egress, "KEYFRAME_INTERVAL", 60)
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
    monkeypatch.setattr(egress, "KEYFRAME_INTERVAL", 0)
    entry = await load(hass, aioclient_mock)
    port = entry.data[CONF_PORT]

    full = ext((0, RED), (1, GREEN), (2, BLUE))
    await send_ddp(port, ddp(RED, GREEN, BLUE))
    assert await arrives(receiver) == full
    await send_ddp(port, ddp(RED, GREEN, BLUE))
    assert await arrives(receiver) == full
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_idle_release_restarts_with_a_full_frame(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first frame after the idle release is whole, even when it equals the last one sent."""
    monkeypatch.setattr(egress, "KEYFRAME_INTERVAL", 60)
    monkeypatch.setattr(bridge, "IDLE_TIMEOUT", 0.1)
    entry = await load(hass, aioclient_mock)
    port = entry.data[CONF_PORT]

    full = ext((0, RED), (1, GREEN), (2, BLUE))
    await send_ddp(port, ddp(RED, GREEN, BLUE))
    assert await arrives(receiver) == full
    await asyncio.sleep(0.3)
    await send_ddp(port, ddp(RED, GREEN, BLUE))
    assert await arrives(receiver) == full
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_resume_restarts_with_a_full_frame(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first frame after pause then resume is whole, even when it equals the last one sent."""
    monkeypatch.setattr(egress, "KEYFRAME_INTERVAL", 60)
    entry = await load(hass, aioclient_mock)
    port = entry.data[CONF_PORT]

    full = ext((0, RED), (1, GREEN), (2, BLUE))
    await send_ddp(port, ddp(RED, GREEN, BLUE))
    assert await arrives(receiver) == full
    entry.runtime_data.bridge.set_paused(True)
    entry.runtime_data.bridge.set_paused(False)
    await send_ddp(port, ddp(RED, GREEN, BLUE))
    assert await arrives(receiver) == full
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_dropped_frame_never_becomes_the_diff_base(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A frame the pacer replaces is never sent, so the next delta is measured against the last one sent."""
    monkeypatch.setattr(egress, "KEYFRAME_INTERVAL", 60)
    entry = await load(hass, aioclient_mock, max_fps=5)
    port = entry.data[CONF_PORT]

    black = (0, 0, 0)
    await send_ddp(port, ddp(RED, black, black))
    assert await arrives(receiver) == ext((0, RED), (1, black), (2, black))
    await send_ddp(port, ddp(BLUE, black, black), ddp(BLUE, GREEN, black))
    assert await arrives(receiver) == ext((0, BLUE), (1, GREEN))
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


async def test_second_rejection_is_ignored(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Two sources rejected at once (a poll and a re-check) still reload once."""
    entry = await load(hass, aioclient_mock)
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        await entry.runtime_data.bridge._on_rejected()
        await entry.runtime_data.bridge._on_rejected()
    reload.assert_called_once_with(entry.entry_id)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_only_a_recovered_enable_rechecks_the_led_count(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A reboot verdict makes the next enable re-read the count once; a release and the unload cancel it."""
    entry = await load(hass, aioclient_mock)
    b = entry.runtime_data.bridge
    b._recheck = recheck = Mock()
    b._on_enabled()
    recheck.start.assert_not_called()

    b._on_verdict(Verdict.REENABLE)
    b._on_enabled()
    b._on_enabled()
    recheck.start.assert_called_once_with(3)

    stops = recheck.stop.call_count
    b.set_paused(True)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert recheck.stop.call_count == stops + 2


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


async def test_foreign_sender_is_dropped_and_counted(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """With a source IP set, another sender makes no PUT and no datagram, and only foreign_dropped moves."""
    entry = await load(hass, aioclient_mock, options={CONF_SOURCE_IP: "192.0.2.1"})
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    with pytest.raises(TimeoutError):
        await arrives(receiver, 0.2)
    assert entry.runtime_data.bridge.foreign_dropped == 1
    assert calls(aioclient_mock, "PUT", "/effects") == 0
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_matching_sender_is_accepted(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """A frame from the configured source address goes out unchanged."""
    entry = await load(hass, aioclient_mock, options={CONF_SOURCE_IP: LOCAL})
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    assert await arrives(receiver) == GOLDEN_EXTCONTROL
    assert entry.runtime_data.bridge.foreign_dropped == 0
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_gamma_corrects_the_wire_and_one_leaves_it_alone(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """Gamma 2.2 sends mid-grey 0x80 as 0x38 while the held frame stays raw; 1.0 is byte-identical."""
    entry = await load(hass, aioclient_mock, options={CONF_GAMMA: 2.2})
    await send_ddp(entry.data[CONF_PORT], ddp((0x80, 0, 0), GREEN, BLUE))
    assert await arrives(receiver) == ext((0, (0x38, 0, 0)), (1, GREEN), (2, BLUE))
    bridge = entry.runtime_data.bridge
    bridge.set_paused(True)
    await send_ddp(entry.data[CONF_PORT], ddp((0x80, 0, 0), BLUE, GREEN))
    bridge.set_paused(False)  # a held frame corrected twice would read far darker than 0x38
    assert await arrives(receiver) == ext((0, (0x38, 0, 0)), (1, BLUE), (2, GREEN))
    assert await hass.config_entries.async_unload(entry.entry_id)

    entry = await load(hass, aioclient_mock, options={CONF_GAMMA: 1.0})
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    assert await arrives(receiver) == GOLDEN_EXTCONTROL
    assert await hass.config_entries.async_unload(entry.entry_id)
