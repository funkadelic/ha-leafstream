"""Tests for the config flow."""

from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData, UnknownFlow
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import (
    CONF_LED_COUNT,
    CONF_MAPPER,
    CONF_MAX_FPS,
    CONF_MODEL,
    CONF_TRANSITION,
    DEFAULT_MAX_FPS,
    DEFAULT_TRANSITION,
    DOMAIN,
    MAX_FPS_MAX,
)

from .conftest import HOST, TOKEN, base_url, load_fixture, register_controller

USER_INPUT = {CONF_HOST: HOST, CONF_TOKEN: TOKEN, CONF_PORT: 4048, CONF_MAX_FPS: 20}


@pytest.fixture(autouse=True)
def no_sockets() -> Iterator[None]:
    """Entries created by the flow set up without binding the DDP port."""
    with patch("custom_components.leafstream.Bridge.async_start"):
        yield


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
        CONF_TRANSITION: DEFAULT_TRANSITION,
    }
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.mapper.led_count == load_fixture("get_length.json")["numLEDs"]


async def test_form_default_fps_is_stored(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """Leaving max FPS at the form default stores the measured default."""
    user_input = {k: v for k, v in USER_INPUT.items() if k != CONF_MAX_FPS}
    result = await _submit(hass, user_input)
    assert result["data"][CONF_MAX_FPS] == DEFAULT_MAX_FPS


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


@pytest.mark.parametrize(
    ("root", "length", "reason", "model"),
    [
        ({"model": "NL22"}, {"numLEDs": 10}, "unsupported_model", "NL22"),
        ({"panelLayout": {}}, {"numLEDs": 10}, "unsupported_model", "NL73K3"),
    ],
)
async def test_unsupported_controller_aborts(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    root: dict[str, Any],
    length: dict[str, Any],
    reason: str,
    model: str,
) -> None:
    """Panel models and panel layouts abort with a reason and the model."""
    register_controller(aioclient_mock, root={**load_fixture("get_root.json"), **root}, length=length)
    result = await _submit(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason
    assert result["description_placeholders"] == {"model": model}


async def test_zero_leds_shows_error_and_can_resubmit(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Zero LEDs is temporary: the form shows no_leds and a later submit succeeds."""
    register_controller(aioclient_mock, length={"numLEDs": 0})
    result = await _submit(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_leds"}
    aioclient_mock.clear_requests()
    register_controller(aioclient_mock)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    "host", ["http://192.0.2.1", "192.0.2.1:16021", "192.0.2.1/api", "[::1]:80", "[::1", "[[::1]]", "[::1]x"]
)
async def test_host_with_scheme_port_or_path_is_rejected(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, host: str
) -> None:
    """Only a bare host is accepted, and nothing is sent to the controller."""
    result = await _submit(hass, {**USER_INPUT, CONF_HOST: host})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_host"}
    assert aioclient_mock.call_count == 0


async def test_second_flow_is_refused(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """With an entry present the flow aborts before showing the form."""
    await _submit(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


@pytest.mark.parametrize(
    ("root", "host_input", "unique_id"),
    [
        ({}, HOST, "S0000000000"),
        ({"serialNo": None}, f"  {HOST}  ", HOST),
    ],
)
async def test_unique_id_is_serial_or_stripped_host(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    root: dict[str, Any],
    host_input: str,
    unique_id: str,
) -> None:
    """The serial wins; without one the stripped host is used."""
    register_controller(aioclient_mock, root={**load_fixture("get_root.json"), **root}, length={"numLEDs": 10})
    result = await _submit(hass, {**USER_INPUT, CONF_HOST: host_input})
    assert result["result"].unique_id == unique_id
    assert result["data"][CONF_HOST] == HOST


async def test_bracketed_ipv6_is_stored_bare(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The brackets are stripped so the UDP sender gets the bare literal."""
    register_controller(aioclient_mock, "[::1]", length={"numLEDs": 10})
    result = await _submit(hass, {**USER_INPUT, CONF_HOST: "[::1]"})
    assert result["data"][CONF_HOST] == "::1"


async def test_concurrent_flows_create_one_entry(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """Two flows started before any entry exists end with exactly one."""
    first = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    second = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    created = await hass.config_entries.flow.async_configure(first["flow_id"], USER_INPUT)
    assert created["type"] is FlowResultType.CREATE_ENTRY
    # Home Assistant drops the pending flow once the single entry exists.
    with pytest.raises(UnknownFlow):
        await hass.config_entries.flow.async_configure(second["flow_id"], USER_INPUT)
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


@pytest.mark.parametrize("port", [0, 65536])
async def test_port_out_of_range_is_rejected(hass: HomeAssistant, mock_controller: AiohttpClientMocker, port: int) -> None:
    """Ports outside 1 to 65535 fail schema validation."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(result["flow_id"], {**USER_INPUT, CONF_PORT: port})


@pytest.mark.parametrize(
    ("port", "fps", "stored_fps"),
    [(1, 1, 1), (65535, MAX_FPS_MAX, MAX_FPS_MAX), (4048, 0, 1), (4048, MAX_FPS_MAX + 1, MAX_FPS_MAX)],
)
async def test_limits_are_applied_and_stored_as_int(
    hass: HomeAssistant, mock_controller: AiohttpClientMocker, port: int, fps: int, stored_fps: int
) -> None:
    """Ports are accepted at the edges and FPS is clamped to 1 up to the measured ceiling."""
    result = await _submit(hass, {**USER_INPUT, CONF_PORT: port, CONF_MAX_FPS: fps})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_PORT] == port
    assert type(result["data"][CONF_PORT]) is int
    assert result["data"][CONF_MAX_FPS] == stored_fps
    assert type(result["data"][CONF_MAX_FPS]) is int
