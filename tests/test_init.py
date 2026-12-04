"""Tests for the integration lifecycle."""

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream import LeafstreamRuntime
from custom_components.leafstream.const import CONF_MAX_FPS, DOMAIN

from .conftest import HOST, TOKEN


async def test_setup_and_unload(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """An entry loads with typed runtime data, then unloads cleanly."""
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: HOST, CONF_TOKEN: TOKEN, CONF_PORT: 4048, CONF_MAX_FPS: 20})
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert isinstance(entry.runtime_data, LeafstreamRuntime)
    assert entry.runtime_data.mapper.led_count == 10

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
