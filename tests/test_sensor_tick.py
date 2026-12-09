"""Tests for the 1 s sensor refresh with a single sensor."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import async_fire_time_changed
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import DOMAIN
from custom_components.leafstream.sensor import _TickSensor

from .conftest import LOCAL, SERIAL, add_entry, register_controller
from .test_sensor import sensor_id

pytestmark = pytest.mark.usefixtures("socket_enabled")


async def test_a_lone_sensor_refreshes_on_the_one_second_tick(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """With the other sensor disabled the 1 s interval still runs, and fps rounds to one decimal."""
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": 3})
    entry = add_entry(hass)
    er.async_get(hass).async_get_or_create(
        "sensor", DOMAIN, f"{SERIAL}_error_count", config_entry=entry, disabled_by=er.RegistryEntryDisabler.USER
    )
    clock = [0.0]
    with patch.object(_TickSensor, "time", lambda _self: clock[0]):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        entity_id = sensor_id(hass, "frames_per_second")
        entry.runtime_data.bridge._egress.frames_sent = 5
        clock[0] = 3.0

        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state == "1.7"  # 1.67 rounds up; truncation would give 1.6
        assert await hass.config_entries.async_unload(entry.entry_id)
