"""Tests for the diagnostics download."""

import json

import pytest
from homeassistant.components.diagnostics.const import REDACTED
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.leafstream.bridge import Mode
from custom_components.leafstream.const import CONF_LED_OFFSET, CONF_SOURCE_IP

from .conftest import LOCAL, SERIAL, TOKEN, add_entry, register_controller
from .test_bridge import load

pytestmark = pytest.mark.usefixtures("socket_enabled")

WLED_IP = "192.0.2.99"


async def test_loaded_entry_shows_bridge_state_without_secrets_or_addresses(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, hass_client: ClientSessionGenerator
) -> None:
    """Token, host, WLED address and serial are redacted; the bridge counters and flags remain."""
    assert await async_setup_component(hass, "diagnostics", {})
    entry = await load(hass, aioclient_mock, options={CONF_SOURCE_IP: WLED_IP, CONF_LED_OFFSET: 5})
    bridge = entry.runtime_data.bridge
    bridge.foreign_dropped = 2
    bridge.short_frames.wled_leds = 7

    result = await get_diagnostics_for_config_entry(hass, hass_client, entry)

    data, options = result["entry"]["data"], result["entry"]["options"]
    assert (data[CONF_TOKEN], data[CONF_HOST], options[CONF_SOURCE_IP]) == (REDACTED, REDACTED, REDACTED)
    assert result["entry"]["unique_id"] == REDACTED
    assert result["bridge"] == {
        "available": True,
        "streaming": False,
        "receiving": False,
        "paused": False,
        "yielded": False,
        "led_count": 3,
        "led_offset": 5,
        "wled_led_count": 7,
        "max_fps": 20,
        "frames_sent": 0,
        "foreign_dropped": 2,
        "errors": {"udp_listener": 0, "udp_sender": 0, "enable_failures": 0},
    }
    text = json.dumps(result)
    for secret in (TOKEN, LOCAL, WLED_IP, SERIAL):
        assert secret not in text
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(("mode", "flags"), [(Mode.PAUSED, (True, False)), (Mode.YIELDED, (False, True))])
async def test_paused_and_yielded_follow_the_bridge_mode(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    hass_client: ClientSessionGenerator,
    mode: Mode,
    flags: tuple[bool, bool],
) -> None:
    """Each mode shows as its own diagnostics flag."""
    assert await async_setup_component(hass, "diagnostics", {})
    entry = await load(hass, aioclient_mock)
    entry.runtime_data.bridge.mode = mode
    result = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert (result["bridge"]["paused"], result["bridge"]["yielded"]) == flags
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_failed_entry_returns_the_redacted_entry_only(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, hass_client: ClientSessionGenerator
) -> None:
    """An entry whose setup was refused has no bridge, and the download still works."""
    assert await async_setup_component(hass, "diagnostics", {})
    register_controller(aioclient_mock, LOCAL, root_status=401)
    entry = add_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR

    result = await get_diagnostics_for_config_entry(hass, hass_client, entry)

    assert set(result) == {"entry"}
    data = result["entry"]["data"]
    assert (data[CONF_TOKEN], data[CONF_HOST], result["entry"]["unique_id"]) == (REDACTED, REDACTED, REDACTED)
    text = json.dumps(result)
    for secret in (TOKEN, LOCAL, SERIAL):
        assert secret not in text
