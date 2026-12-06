"""Tests for the Streaming binary sensor."""

import asyncio

import pytest
from homeassistant.const import CONF_PORT, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import DOMAIN

from .conftest import GOLDEN_DDP, SERIAL
from .test_bridge import load, send_ddp

pytestmark = pytest.mark.usefixtures("socket_enabled")


def streaming_id(hass: HomeAssistant) -> str:
    entity_id = er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, f"{SERIAL}_streaming")
    assert entity_id is not None
    return entity_id


async def state_of(hass: HomeAssistant, entity_id: str, wanted: str) -> None:
    """Wait for a pushed state change to land."""
    for _ in range(200):
        if hass.states.get(entity_id).state == wanted:
            break
        await asyncio.sleep(0.01)
    assert hass.states.get(entity_id).state == wanted


async def start_streaming(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> tuple[MockConfigEntry, str]:
    """Load an entry and send one frame; returns the entry and the Streaming sensor ID once it reads on."""
    entry = await load(hass, aioclient_mock)
    entity_id = streaming_id(hass)
    assert hass.states.get(entity_id).state == STATE_OFF
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await state_of(hass, entity_id, STATE_ON)
    return entry, entity_id


async def test_a_frame_turns_streaming_on_beside_paused(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The display PUT's success pushes Streaming on; it shares the Paused switch's device."""
    entry, entity_id = await start_streaming(hass, aioclient_mock)
    registry = er.async_get(hass)
    paused = registry.async_get(registry.async_get_entity_id("switch", DOMAIN, f"{SERIAL}_paused"))
    streaming = registry.async_get(entity_id)
    assert streaming.device_id == paused.device_id
    assert streaming.entity_category is None
    assert streaming.original_device_class == "running"
    assert await hass.config_entries.async_unload(entry.entry_id)
