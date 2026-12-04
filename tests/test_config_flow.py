"""Tests for the config flow."""

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import (
    CONF_LED_COUNT,
    CONF_MAPPER,
    CONF_MAX_FPS,
    CONF_MODEL,
    DOMAIN,
)

from .conftest import HOST, TOKEN, load_fixture

USER_INPUT = {CONF_HOST: HOST, CONF_TOKEN: TOKEN, CONF_PORT: 4048, CONF_MAX_FPS: 20}


async def test_user_flow_creates_entry(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """Submitting the form creates a loaded entry holding model, LED count and mapper."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_HOST: HOST,
        CONF_TOKEN: TOKEN,
        CONF_PORT: 4048,
        CONF_MAX_FPS: 20,
        CONF_LED_COUNT: load_fixture("get_length.json")["numLEDs"],
        CONF_MODEL: load_fixture("get_root.json")["model"],
        CONF_MAPPER: "index",
    }
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.mapper.led_count == load_fixture("get_length.json")["numLEDs"]
