"""Tests for the diagnostic sensors and their shared tick."""

import asyncio
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import datetime
from unittest.mock import Mock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import CONF_SOURCE_IP, DOMAIN
from custom_components.leafstream.ddp import BENIGN_DROPS, DropReason
from custom_components.leafstream.sensor import FramesPerSecondSensor, _Tick
from custom_components.leafstream.status import fault_counts

from .conftest import GOLDEN_DDP, LOCAL, SERIAL, add_entry, ddp_port, register_controller, until
from .test_bridge import load, receiver, send_ddp

pytestmark = pytest.mark.usefixtures("socket_enabled")
__all__ = ["receiver"]


def sensor_id(hass: HomeAssistant, key: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{SERIAL}_{key}")
    assert entity_id is not None
    return entity_id


_ACTIONS: list[Callable[[datetime], None]] = []
_CLOCK = [0.0]  # the tick clock, in loop seconds


def _track(_hass: HomeAssistant, action: Callable[[datetime], None], *_args: object, **_kwargs: object) -> Mock:
    _ACTIONS.append(action)
    return Mock()


@pytest.fixture(autouse=True)
def manual_tick() -> Iterator[None]:
    """Keep the real 1 s interval from firing mid-test; tick() runs the shared callback by hand on a fake clock."""
    _ACTIONS.clear()
    _CLOCK[0] = 0.0
    with (
        patch("custom_components.leafstream.sensor.async_track_time_interval", _track),
        patch.object(_Tick, "time", lambda _self: _CLOCK[0]),
    ):
        yield


def tick(hass: HomeAssistant, seconds: float = 1.0) -> None:
    """Advance the tick clock and run the shared callback once."""
    _CLOCK[0] += seconds
    for action in tuple(_ACTIONS):
        action(dt_util.utcnow())


async def one_frame(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Send a frame and wait until the pacer has sent it."""
    await send_ddp(ddp_port(), GOLDEN_DDP)
    for _ in range(200):
        if entry.runtime_data.bridge.frames_sent:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the frame was never sent")


async def test_frames_per_second_counts_since_the_last_tick(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """One frame reads 1 on the next tick and 0 on the one after; the sensor is diagnostic on the Paused device."""
    entry = await load(hass, aioclient_mock)
    entity_id = sensor_id(hass, "frames_per_second")
    assert hass.states.get(entity_id).state == "0.0"

    await one_frame(hass, entry)
    tick(hass)
    state = hass.states.get(entity_id)
    attrs = state.attributes
    assert (state.state, attrs["unit_of_measurement"], attrs["state_class"]) == ("1.0", "fps", "measurement")
    tick(hass)
    assert hass.states.get(entity_id).state == "0.0"

    registry = er.async_get(hass)
    paused = registry.async_get(registry.async_get_entity_id("switch", DOMAIN, f"{SERIAL}_paused"))
    sensor = registry.async_get(entity_id)
    assert (sensor.device_id, sensor.entity_category, sensor.disabled) == (paused.device_id, er.EntityCategory.DIAGNOSTIC, False)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_steady_value_writes_no_state(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A tick that finds the same value leaves last_reported alone."""
    entry = await load(hass, aioclient_mock)
    entity_id = sensor_id(hass, "frames_per_second")
    before = hass.states.get(entity_id).last_reported

    tick(hass)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).last_reported == before
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_the_tick_is_registered_once_and_cancelled_at_unload(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """One interval serves the sensors; unloading removes the last sensor and cancels it."""
    cancel = Mock()
    with patch("custom_components.leafstream.sensor.async_track_time_interval", return_value=cancel) as track:
        entry = await load(hass, aioclient_mock)
        track.assert_called_once()
        cancel.assert_not_called()
        assert await hass.config_entries.async_unload(entry.entry_id)
    cancel.assert_called_once_with()


async def test_a_disabled_sensor_is_never_added_or_ticked(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """With every sensor disabled in the registry, the tick is never registered."""
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": 3})
    entry = add_entry(hass, enable_fps=False)
    for key in ("frames_per_second", "error_count", "led_count"):
        er.async_get(hass).async_get_or_create(
            "sensor", DOMAIN, f"{SERIAL}_{key}", config_entry=entry, disabled_by=er.RegistryEntryDisabler.USER
        )
    with patch("custom_components.leafstream.sensor.async_track_time_interval", wraps=async_track_time_interval) as track:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        track.assert_not_called()
        assert not [s for s in hass.states.async_all("sensor")]
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_new_install_has_frames_per_second_disabled_and_the_other_sensors_enabled(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Only Frames per second is registered disabled by the integration on a first install."""
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": 3})
    entry = add_entry(hass, enable_fps=False)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    fps = sensor_id(hass, "frames_per_second")
    assert registry.async_get(fps).disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(fps) is None
    for key in ("error_count", "led_count"):
        entity_id = sensor_id(hass, key)
        assert registry.async_get(entity_id).disabled_by is None
        assert hass.states.get(entity_id) is not None
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_the_interval_outlives_all_but_the_last_sensor(hass: HomeAssistant) -> None:
    """A second sensor reuses the running interval; only removing the last one cancels it."""
    cancel = Mock()
    first, second = Mock(), Mock()
    with patch("custom_components.leafstream.sensor.async_track_time_interval", return_value=cancel) as track:
        shared = _Tick(hass)
        remove_first, remove_second = shared.add(first), shared.add(second)
        track.assert_called_once()
        shared._fire(dt_util.utcnow())
        first.refresh.assert_called_once_with()
        second.refresh.assert_called_once_with()
        remove_first()
        cancel.assert_not_called()
        remove_second()
        cancel.assert_called_once_with()


def with_flags(flags: int, offset: int = 0) -> bytes:
    """GOLDEN_DDP with other flag bits (and optionally another offset)."""
    return bytes([flags]) + GOLDEN_DDP[1:4] + offset.to_bytes(4) + GOLDEN_DDP[8:]


async def test_a_frame_the_delta_encoder_skips_is_not_counted(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """An unchanged frame puts nothing on the wire, so the count does not move."""
    entry = await load(hass, aioclient_mock)
    bridge = entry.runtime_data.bridge
    await one_frame(hass, entry)

    with patch.object(bridge._egress._delta, "_now", lambda: bridge._egress._delta._keyed_at):  # no keyframe can fall due
        bridge._egress.send(GOLDEN_DDP[10:])
    assert bridge.frames_sent == 1
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_frames_per_second_divides_by_the_real_tick_gap(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A tick that runs late reports frames per elapsed second, not per tick, to one decimal."""
    entry = await load(hass, aioclient_mock)
    entity_id = sensor_id(hass, "frames_per_second")
    bridge = entry.runtime_data.bridge
    bridge._egress.frames_sent += 40
    tick(hass, seconds=2)  # the first tick is late too: divided by the time since the sensor was added
    assert hass.states.get(entity_id).state == "20.0"
    bridge._egress.frames_sent += 20
    tick(hass)
    assert hass.states.get(entity_id).state == "20.0"
    bridge._egress.frames_sent += 1
    tick(hass, seconds=2)
    assert hass.states.get(entity_id).state == "0.5"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_frames_sent_before_the_sensor_joined_are_not_counted(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The baseline is the count and the clock at the moment the sensor is added."""
    entry = await load(hass, aioclient_mock)
    bridge = entry.runtime_data.bridge
    bridge._egress.frames_sent = 7
    _CLOCK[0] = 5.0
    shared = _Tick(hass)
    sensor = FramesPerSecondSensor(entry, shared)
    await sensor.async_added_to_hass()
    bridge._egress.frames_sent += 10
    shared.now = 7.0
    assert sensor.read() == 5.0
    sensor._call_on_remove_callbacks()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_frame_that_fails_to_send_is_not_counted(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A local send failure leaves the count alone, and the retry goes out in full."""
    entry = await load(hass, aioclient_mock)
    bridge = entry.runtime_data.bridge
    await one_frame(hass, entry)
    with patch.object(bridge._egress.endpoint, "send", return_value=False):
        bridge._egress.send(bytes(len(GOLDEN_DDP[10:])))
    assert bridge.frames_sent == 1
    bridge._egress.send(bytes(len(GOLDEN_DDP[10:])))  # the same frame again goes out in full, not as a skipped delta
    assert bridge.frames_sent == 2
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_errors_count_faults_but_not_benign_drops(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """A short datagram counts; query, storage and out-of-range packets do not."""
    entry = await load(hass, aioclient_mock)
    entity_id = sensor_id(hass, "error_count")
    bridge = entry.runtime_data.bridge
    assert hass.states.get(entity_id).state == "0"

    await send_ddp(ddp_port(), with_flags(0x43), with_flags(0x49), with_flags(0x41, offset=0x100))
    await until(lambda: sum(bridge._assembler.drops.values()) == 3)
    await send_ddp(ddp_port(), GOLDEN_DDP[:5])
    await until(lambda: bridge._assembler.drops[DropReason.SHORT])
    tick(hass)
    assert hass.states.get(entity_id).state == "1"
    assert hass.states.get(entity_id).attributes["state_class"] == "total_increasing"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_failed_display_put_counts_as_an_error(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """The controller answering the display PUT with 500 adds one."""
    entry = await load(hass, aioclient_mock)
    aioclient_mock.clear_requests()
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": 3}, effects_status=500)

    await send_ddp(ddp_port(), GOLDEN_DDP)
    await until(lambda: entry.runtime_data.bridge.error_counts()["enable_failures"])
    tick(hass)
    assert hass.states.get(sensor_id(hass, "error_count")).state == "1"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_filtered_source_adds_no_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """Packets from another address count only as foreign, so a flood cannot inflate Errors."""
    entry = await load(hass, aioclient_mock, options={CONF_SOURCE_IP: "192.0.2.77"})
    bridge = entry.runtime_data.bridge

    await send_ddp(ddp_port(), GOLDEN_DDP[:5], with_flags(0x43))
    await until(lambda: bridge.foreign_dropped == 2)
    tick(hass)
    assert hass.states.get(sensor_id(hass, "error_count")).state == "0"
    assert await hass.config_entries.async_unload(entry.entry_id)


def test_fault_counts_leave_out_the_benign_reasons() -> None:
    """Every other drop reason is a key; an absent endpoint counts 0 and enable failures pass through."""
    drops = Counter({reason: 2 for reason in DropReason})
    listener = Mock(errors=3)
    counts = fault_counts(drops, listener, None, 4)
    assert set(counts) == {f"ddp_{r}" for r in DropReason if r not in BENIGN_DROPS} | {
        "udp_listener",
        "udp_sender",
        "enable_failures",
    }
    assert (counts["ddp_short"], counts["udp_listener"], counts["udp_sender"], counts["enable_failures"]) == (2, 3, 0, 4)


async def test_errors_never_decrease_when_a_stop_zeroes_the_sockets(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Total-increasing: a lower reading after sockets close leaves the sensor at its high mark."""
    entry = await load(hass, aioclient_mock)
    entity_id = sensor_id(hass, "error_count")
    counts = {"udp_listener": 3}
    with patch.object(entry.runtime_data.bridge, "error_counts", side_effect=lambda: counts):
        tick(hass)
        assert hass.states.get(entity_id).state == "3"
        counts["udp_listener"] = 0
        tick(hass)
        assert hass.states.get(entity_id).state == "3"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_error_counts_answer_after_stop(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Once the sockets are closed their error counts read 0."""
    entry = await load(hass, aioclient_mock)
    bridge = entry.runtime_data.bridge
    await bridge.async_stop()
    counts = bridge.error_counts()
    assert (counts["udp_listener"], counts["udp_sender"]) == (0, 0)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_two_sensors_share_one_tick_and_one_device(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """One interval serves the tick sensors; the six entities sit on one device and the sensors are enabled diagnostics."""
    with patch("custom_components.leafstream.sensor.async_track_time_interval", wraps=async_track_time_interval) as track:
        entry = await load(hass, aioclient_mock)
        track.assert_called_once()
        registry = er.async_get(hass)
        entities = er.async_entries_for_config_entry(registry, entry.entry_id)
        assert len({e.device_id for e in entities}) == 1
        assert len(entities) == 6
        sensors = [e for e in entities if e.domain == "sensor"]
        assert {e.unique_id for e in sensors} == {f"{SERIAL}_{k}" for k in ("frames_per_second", "error_count", "led_count")}
        assert all(e.entity_category is er.EntityCategory.DIAGNOSTIC and not e.disabled for e in sensors)
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_led_count_shows_the_controllers_count(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The LED count is a diagnostic sensor that stays available while the controller is down."""
    entry = await load(hass, aioclient_mock)
    entity_id = sensor_id(hass, "led_count")
    assert hass.states.get(entity_id).state == "3"
    assert er.async_get(hass).async_get(entity_id).entity_category is er.EntityCategory.DIAGNOSTIC

    status = entry.runtime_data.bridge.status
    while status.available:
        status.miss()
    status.notify()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "3"
    assert await hass.config_entries.async_unload(entry.entry_id)
