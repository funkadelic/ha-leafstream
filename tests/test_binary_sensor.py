"""Tests for the Streaming and WLED binary sensors."""

import asyncio
from unittest.mock import patch

import pytest
from homeassistant.const import CONF_PORT, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_report_event
from pytest_homeassistant.common import MockConfigEntry, async_capture_events
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream import bridge, watcher
from custom_components.leafstream.bridge import Mode
from custom_components.leafstream.const import CONF_SOURCE_IP, DOMAIN

from .conftest import GOLDEN_DDP, LOCAL, SERIAL, register_controller, state_of
from .test_bridge import load, send_ddp

pytestmark = pytest.mark.usefixtures("socket_enabled")


def streaming_id(hass: HomeAssistant) -> str:
    entity_id = er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, f"{SERIAL}_streaming")
    assert entity_id is not None
    return entity_id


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


async def test_idle_wled_turns_streaming_off(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The idle release pushes Streaming off with no timer of the entity's own."""
    monkeypatch.setattr(bridge, "IDLE_TIMEOUT", 0.2)
    entry, entity_id = await start_streaming(hass, aioclient_mock)
    await state_of(hass, entity_id, STATE_OFF)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_pause_turns_streaming_off_then_a_frame_back_on(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Pausing releases the lights; after resuming, the next frame streams again."""
    entry, entity_id = await start_streaming(hass, aioclient_mock)
    paused = er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{SERIAL}_paused")

    await hass.services.async_call("switch", "turn_on", {"entity_id": paused}, blocking=True)
    assert hass.states.get(entity_id).state == STATE_OFF
    await hass.services.async_call("switch", "turn_off", {"entity_id": paused}, blocking=True)
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await state_of(hass, entity_id, STATE_ON)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_rejected_token_turns_streaming_off_before_the_reload(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A poll answered 401 stops the bridge, and Streaming reads off while the reload is still pending."""
    monkeypatch.setattr(watcher, "POLL_INTERVAL", 0.05)
    entry = await load(hass, aioclient_mock)
    entity_id = streaming_id(hass)
    aioclient_mock.clear_requests()
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": 3}, root_status=401)
    changes = async_capture_events(hass, "state_changed")

    seen: list[str] = []
    with patch.object(
        hass.config_entries, "async_schedule_reload", side_effect=lambda _id: seen.append(hass.states.get(entity_id).state)
    ) as reload:
        await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
        await state_of(hass, entity_id, STATE_ON)
        await state_of(hass, entity_id, STATE_OFF)
    reload.assert_called_once_with(entry.entry_id)
    assert seen == [STATE_OFF]
    assert [e.data["new_state"].state for e in changes if e.data["entity_id"] == entity_id] == [STATE_ON, STATE_OFF]
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_frames_write_no_state_and_nothing_polls(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Only bridge transitions write state: a burst of frames adds none, and no entity polls."""
    entry, entity_id = await start_streaming(hass, aioclient_mock)
    paused = er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{SERIAL}_paused")
    assert [hass.data[domain].get_entity(e).should_poll for domain, e in (("binary_sensor", entity_id), ("switch", paused))] == [
        False,
        False,
    ]
    writes = async_capture_events(hass, "state_changed")
    async_track_state_report_event(hass, [entity_id], writes.append)

    for _ in range(20):
        await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await asyncio.sleep(0.3)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [e for e in writes if e.data["entity_id"] == entity_id] == []
    assert await hass.config_entries.async_unload(entry.entry_id)


def wled_id(hass: HomeAssistant) -> str:
    entity_id = er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, f"{SERIAL}_wled")
    assert entity_id is not None
    return entity_id


async def test_wled_connects_on_a_frame_even_while_paused_and_disconnects_on_idle(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """WLED reads connected from the first frame while paused, and disconnected once WLED goes quiet."""
    monkeypatch.setattr(bridge, "IDLE_TIMEOUT", 1.0)
    entry = await load(hass, aioclient_mock)
    entity_id = wled_id(hass)
    entity = er.async_get(hass).async_get(entity_id)
    assert (entity.original_device_class, entity.entity_category) == ("connectivity", er.EntityCategory.DIAGNOSTIC)
    assert hass.states.get(entity_id).state == STATE_OFF
    entry.runtime_data.bridge.set_paused(True)
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await state_of(hass, entity_id, STATE_ON)
    assert hass.states.get(streaming_id(hass)).state == STATE_OFF
    await state_of(hass, entity_id, STATE_OFF)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_wled_stays_available_while_the_controller_is_down(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Frame arrival does not depend on the controller answering."""
    entry = await load(hass, aioclient_mock)
    status = entry.runtime_data.bridge.status
    status.available = False
    status.notify()
    await hass.async_block_till_done()
    assert hass.states.get(streaming_id(hass)).state == "unavailable"
    assert hass.states.get(wled_id(hass)).state == STATE_OFF
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_only_an_accepted_frame_connects_wled_and_a_stop_disconnects_it(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A foreign or malformed packet leaves WLED disconnected; a frame while handed off connects it; a stop clears it."""
    entry = await load(hass, aioclient_mock, options={CONF_SOURCE_IP: "192.0.2.1"})
    bridge_ = entry.runtime_data.bridge
    bridge_._on_datagram(GOLDEN_DDP, ("192.0.2.99", 4048))
    bridge_._on_datagram(GOLDEN_DDP[:5], ("192.0.2.1", 4048))
    assert bridge_.receiving is False
    bridge_.mode = Mode.YIELDED
    bridge_._on_datagram(GOLDEN_DDP, ("192.0.2.1", 4048))
    assert bridge_.receiving is True
    await state_of(hass, wled_id(hass), STATE_ON)
    await bridge_.async_stop()
    await hass.async_block_till_done()
    assert bridge_.receiving is False
    assert hass.states.get(wled_id(hass)).state == STATE_OFF
    assert await hass.config_entries.async_unload(entry.entry_id)
