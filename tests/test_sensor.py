"""Tests for the diagnostic sensors and their shared tick."""

import asyncio
from datetime import timedelta
from unittest.mock import Mock, patch

import pytest
from homeassistant.const import CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import DOMAIN
from custom_components.leafstream.sensor import _Tick

from .conftest import GOLDEN_DDP, LOCAL, SERIAL, add_entry, register_controller
from .test_bridge import load, send_ddp

pytestmark = pytest.mark.usefixtures("socket_enabled")


def sensor_id(hass: HomeAssistant, key: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{SERIAL}_{key}")
    assert entity_id is not None
    return entity_id


def tick(hass: HomeAssistant) -> None:
    """Run the shared 1 s interval once."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))


async def one_frame(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Send a frame and wait until the pacer has sent it."""
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    for _ in range(200):
        if entry.runtime_data.bridge.frames_sent:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the frame was never sent")


async def test_frames_per_second_counts_since_the_last_tick(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """One frame reads 1 on the next tick and 0 on the one after; the sensor is diagnostic on the Paused device."""
    entry = await load(hass, aioclient_mock)
    entity_id = sensor_id(hass, "frames_per_second")
    assert hass.states.get(entity_id).state == "0"

    await one_frame(hass, entry)
    tick(hass)
    state = hass.states.get(entity_id)
    assert (state.state, state.attributes["unit_of_measurement"], state.attributes["state_class"]) == ("1", "fps", "measurement")
    tick(hass)
    assert hass.states.get(entity_id).state == "0"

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
    """With the only sensor disabled in the registry, the tick is never registered."""
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": 3})
    entry = add_entry(hass)
    er.async_get(hass).async_get_or_create(
        "sensor", DOMAIN, f"{SERIAL}_frames_per_second", config_entry=entry, disabled_by=er.RegistryEntryDisabler.USER
    )
    with patch("custom_components.leafstream.sensor.async_track_time_interval", wraps=async_track_time_interval) as track:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        track.assert_not_called()
        assert hass.states.get(sensor_id(hass, "frames_per_second")) is None
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_the_interval_outlives_all_but_the_last_sensor(hass: HomeAssistant) -> None:
    """A second sensor reuses the running interval; only removing the last one cancels it."""
    cancel = Mock()
    first, second = Mock(), Mock()
    with patch("custom_components.leafstream.sensor.async_track_time_interval", return_value=cancel) as track:
        shared = _Tick(hass)
        remove_first, remove_second = shared.add(first), shared.add(second)
        track.assert_called_once()
        shared._fire(None)
        first.refresh.assert_called_once_with()
        second.refresh.assert_called_once_with()
        remove_first()
        cancel.assert_not_called()
        remove_second()
        cancel.assert_called_once_with()
