"""Tests for the config flow."""

from typing import Any

import pytest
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

from .conftest import HOST, TOKEN, base_url, load_fixture, register_controller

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


async def _submit(hass: HomeAssistant, user_input: dict[str, Any] = USER_INPUT) -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    return await hass.config_entries.flow.async_configure(result["flow_id"], user_input)


async def test_invalid_token_shows_error_and_hides_token(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    """A rejected token shows invalid_auth and never reaches the log."""
    register_controller(aioclient_mock, root_status=401)
    result = await _submit(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    assert TOKEN not in caplog.text


async def test_unreachable_controller_shows_error_and_hides_token(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    """A timeout shows cannot_connect and never reaches the log."""
    aioclient_mock.get(f"{base_url()}/", exc=TimeoutError)
    result = await _submit(hass)
    assert result["errors"] == {"base": "cannot_connect"}
    assert TOKEN not in caplog.text


async def test_malformed_led_count_shows_cannot_connect(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A fractional numLEDs is treated as a bad answer."""
    register_controller(aioclient_mock, length={"numLEDs": 50.0})
    result = await _submit(hass)
    assert result["errors"] == {"base": "cannot_connect"}


async def test_form_recovers_and_keeps_entered_values(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """After an error the form keeps host, port and FPS, and a good resubmit creates the entry."""
    register_controller(aioclient_mock, root_status=401)
    user_input = {**USER_INPUT, CONF_PORT: 5000, CONF_MAX_FPS: 30}
    result = await _submit(hass, user_input)
    schema = {str(k): k for k in result["data_schema"].schema}
    assert schema[CONF_HOST].description == {"suggested_value": HOST}
    assert schema[CONF_PORT].description == {"suggested_value": 5000}
    assert schema[CONF_MAX_FPS].description == {"suggested_value": 30}

    aioclient_mock.clear_requests()
    register_controller(aioclient_mock)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input)
    assert result["type"] is FlowResultType.CREATE_ENTRY
