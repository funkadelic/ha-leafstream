"""Tests for the Paused switch and its effect on the data path."""

import asyncio

import pytest
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import CONF_PORT, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, mock_restore_cache
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse
from yarl import URL

from custom_components.leafstream import bridge
from custom_components.leafstream.const import DOMAIN

from .conftest import GOLDEN_DDP, LOCAL, add_entry, base_url, calls, register_controller
from .test_bridge import send_ddp

pytestmark = pytest.mark.usefixtures("socket_enabled")


async def setup(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    restored: str | None,
    disabled_by: er.RegistryEntryDisabler | None = None,
) -> tuple[MockConfigEntry, str]:
    """Load an entry whose Paused switch has a stored state; returns the entry and switch ID."""
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": 3})
    entry = add_entry(hass)
    switch = er.async_get(hass).async_get_or_create(
        "switch",
        DOMAIN,
        f"{entry.entry_id}_paused",
        config_entry=entry,
        suggested_object_id="leafstream_paused",
        disabled_by=disabled_by,
    )
    if restored is not None:
        mock_restore_cache(hass, [State(switch.entity_id, restored)])
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry, switch.entity_id


async def settle(hass: HomeAssistant) -> None:
    """Let a loopback datagram arrive and any display PUT and paced send finish."""
    await asyncio.sleep(0.1)
    await hass.async_block_till_done(wait_background_tasks=True)
    await asyncio.sleep(0.1)


def sent(entry: MockConfigEntry) -> int:
    return int(entry.runtime_data.bridge._pacer.sent)


async def turn(hass: HomeAssistant, entity_id: str, service: str) -> None:
    await hass.services.async_call("switch", service, {"entity_id": entity_id}, blocking=True)


async def test_restored_on_holds_then_resume_streams_held_frame(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A paused bridge touches nothing; switching off streams the frame it held."""
    entry, entity_id = await setup(hass, aioclient_mock, STATE_ON)
    after_setup = len(aioclient_mock.mock_calls)
    assert hass.states.get(entity_id).state == STATE_ON

    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await settle(hass)
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry), len(aioclient_mock.mock_calls)) == (0, 0, after_setup)

    await turn(hass, entity_id, "turn_off")
    await settle(hass)
    assert hass.states.get(entity_id).state == "off"
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (1, 1)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_stale_held_frame_is_dropped_on_resume(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A held frame at or past the max age is not sent; the next frame streams."""
    monkeypatch.setattr(bridge, "HELD_MAX_AGE", 0)
    entry, entity_id = await setup(hass, aioclient_mock, STATE_ON)

    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await settle(hass)
    await turn(hass, entity_id, "turn_off")
    await settle(hass)
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (0, 0)

    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await settle(hass)
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (1, 1)
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("restored", ["off", STATE_UNAVAILABLE, STATE_UNKNOWN, None])
async def test_anything_but_on_streams(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, restored: str | None) -> None:
    """Only a stored on pauses; every other stored value, and none, streams."""
    entry, entity_id = await setup(hass, aioclient_mock, restored)
    assert hass.states.get(entity_id).state == "off"

    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await settle(hass)
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (1, 1)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_switch_disabled_at_setup_streams(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """With no switch added, setup un-pauses even when the last stored state was on."""
    entry, entity_id = await setup(hass, aioclient_mock, STATE_ON, er.RegistryEntryDisabler.USER)
    assert hass.states.get(entity_id) is None

    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await settle(hass)
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (1, 1)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_switch_disabled_at_runtime_while_paused_streams(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Disabling a paused switch un-pauses without reloading the entry."""
    entry, entity_id = await setup(hass, aioclient_mock, STATE_ON)
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await settle(hass)
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (0, 0)

    er.async_get(hass).async_update_entity(entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    await settle(hass)
    assert hass.states.get(entity_id) is None
    assert entry.state is ConfigEntryState.LOADED
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (1, 1)
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("restored", [STATE_ON, "off"])
async def test_switch_removed_streams(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, restored: str) -> None:
    """Removing the switch from the registry leaves the bridge streaming, paused or not."""
    entry, entity_id = await setup(hass, aioclient_mock, restored)
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await settle(hass)

    er.async_get(hass).async_remove(entity_id)
    await settle(hass)
    assert hass.states.get(entity_id) is None
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (1, 1)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_switch_disabled_at_runtime_while_off_changes_nothing(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Disabling an off switch does not reset the enabler."""
    entry, entity_id = await setup(hass, aioclient_mock, "off")
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await settle(hass)
    assert calls(aioclient_mock, "PUT", "/effects") == 1

    er.async_get(hass).async_update_entity(entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    await settle(hass)
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await settle(hass)
    assert calls(aioclient_mock, "PUT", "/effects") == 1
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_disabling_the_config_entry_while_paused_sends_nothing(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The entry unloads without un-pausing first."""
    entry, _ = await setup(hass, aioclient_mock, STATE_ON)
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await settle(hass)
    bridge_ = entry.runtime_data.bridge

    await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    await settle(hass)
    assert (calls(aioclient_mock, "PUT", "/effects"), bridge_._pacer.sent) == (0, 0)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_pause_survives_reload_and_entity_identity(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Pausing, then reloading the entry, leaves it paused and holding frames."""
    entry, entity_id = await setup(hass, aioclient_mock, "off")
    state = hass.states.get(entity_id)
    assert state.name.endswith("Paused")
    entity = er.async_get(hass).async_get(entity_id)
    assert entity.unique_id == f"{entry.entry_id}_paused"
    device = dr.async_get(hass).async_get(entity.device_id)
    assert (DOMAIN, entry.entry_id) in device.identifiers

    await turn(hass, entity_id, "turn_on")
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == STATE_ON

    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await settle(hass)
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (0, 0)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_pausing_a_live_stream_stops_the_frames(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Frames after a pause send nothing; resuming runs the display PUT again before the held frame goes out."""
    entry, entity_id = await setup(hass, aioclient_mock, "off")
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await settle(hass)
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (1, 1)

    await turn(hass, entity_id, "turn_on")
    after_pause = len(aioclient_mock.mock_calls)
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await settle(hass)
    assert (sent(entry), len(aioclient_mock.mock_calls)) == (1, after_pause)

    await turn(hass, entity_id, "turn_off")
    await settle(hass)
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (2, 2)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_turning_off_an_unpaused_switch_does_not_rearm(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Resuming when nothing was paused leaves the running stream alone."""
    entry, entity_id = await setup(hass, aioclient_mock, "off")
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await settle(hass)

    await turn(hass, entity_id, "turn_off")
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await settle(hass)
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (1, 2)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_pause_cancels_an_inflight_display_put(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A PUT pending at pause never enables the pacer; resume sends a second PUT, and only its success sends."""
    gates = [asyncio.Event(), asyncio.Event()]
    started = [asyncio.Event(), asyncio.Event()]

    async def gated_put(method: str, url: URL, data: object) -> AiohttpClientMockResponse:
        index = calls(aioclient_mock, "PUT", "/effects") - 1
        started[index].set()
        await gates[index].wait()
        return AiohttpClientMockResponse(method, url, status=204)

    aioclient_mock.put(f"{base_url(LOCAL)}/effects", side_effect=gated_put)
    entry, entity_id = await setup(hass, aioclient_mock, "off")
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    async with asyncio.timeout(2):
        await started[0].wait()

    await turn(hass, entity_id, "turn_on")
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    gates[0].set()
    await settle(hass)
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (1, 0)

    await turn(hass, entity_id, "turn_off")
    async with asyncio.timeout(2):
        await started[1].wait()
    assert sent(entry) == 0
    gates[1].set()
    await settle(hass)
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (2, 1)
    assert await hass.config_entries.async_unload(entry.entry_id)
