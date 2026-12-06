"""Tests for the config flow."""

import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData, UnknownFlow
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components import leafstream
from custom_components.leafstream.const import (
    CONF_GAMMA,
    CONF_HOST_KEYED,
    CONF_LED_COUNT,
    CONF_MAPPER,
    CONF_MAX_FPS,
    CONF_MODEL,
    CONF_TRANSITION,
    DEFAULT_GAMMA,
    DEFAULT_MAX_FPS,
    DEFAULT_TRANSITION,
    DOMAIN,
    MAX_FPS_MAX,
)

from .conftest import HOST, TOKEN, base_url, load_fixture, register_controller

SETTINGS = {CONF_PORT: 4048, CONF_MAX_FPS: 20}


@pytest.fixture(autouse=True)
def no_sockets() -> Iterator[None]:
    """Entries created by the flow set up without binding the DDP port."""
    with patch("custom_components.leafstream.Bridge.async_start"):
        yield


@pytest.fixture(autouse=True)
def port_free() -> Iterator[AsyncMock]:
    """The DDP port reads as free; a test flips the mock to refuse it."""
    with patch("custom_components.leafstream.config_flow.port_free", AsyncMock(return_value=True)) as mock:
        yield mock


def add_core_entry(hass: HomeAssistant, host: str = HOST, token: str | None = TOKEN) -> None:
    """Add a core Nanoleaf entry the flow can read a token from."""
    MockConfigEntry(domain="nanoleaf", data={CONF_HOST: host, CONF_TOKEN: token}).add_to_hass(hass)


async def _host_step(hass: HomeAssistant, host: str = HOST) -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    return await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: host})


async def _submit(
    hass: HomeAssistant, host: str = HOST, token: str = TOKEN, settings: dict[str, Any] = SETTINGS
) -> dict[str, Any]:
    """Host, typed token and settings in one go, with no core entry present."""
    result = await _host_step(hass, host)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: token})
    return await hass.config_entries.flow.async_configure(result["flow_id"], settings)


async def test_core_token_flow_creates_entry(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """A core entry for the same host offers its token; the new entry keeps a copy and splits data from options."""
    add_core_entry(hass)
    result = await _host_step(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "token_source"
    assert result["menu_options"] == ["core_token", "manual_token"]

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "core_token"})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "settings"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], SETTINGS)
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_HOST: HOST,
        CONF_TOKEN: TOKEN,
        CONF_LED_COUNT: load_fixture("get_length.json")["numLEDs"],
        CONF_MODEL: load_fixture("get_root.json")["model"],
        CONF_MAPPER: "index",
        CONF_HOST_KEYED: False,
    }
    assert result["options"] == {
        CONF_PORT: 4048,
        CONF_MAX_FPS: 20,
        CONF_TRANSITION: DEFAULT_TRANSITION,
        CONF_GAMMA: DEFAULT_GAMMA,
    }
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.mapper.led_count == load_fixture("get_length.json")["numLEDs"]


async def test_core_token_rejected_lands_on_token_form(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A core token the controller refuses sends the user to type one."""
    add_core_entry(hass)
    register_controller(aioclient_mock, root_status=401)
    result = await _host_step(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "core_token"})
    assert result["step_id"] == "manual_token"
    assert result["errors"] == {"base": "invalid_auth"}


@pytest.mark.parametrize(("length", "error"), [({"numLEDs": 0}, "no_leds"), ({"numLEDs": 50.0}, "cannot_connect")])
async def test_bad_controller_returns_to_host_form(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, length: dict[str, Any], error: str
) -> None:
    """No lights or a bad answer goes back to the host form, keeping the host."""
    register_controller(aioclient_mock, length=length)
    result = await _host_step(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: TOKEN})
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": error}
    schema = {str(k): k for k in result["data_schema"].schema}
    assert schema[CONF_HOST].description == {"suggested_value": HOST}


@pytest.mark.parametrize(
    ("root", "model"),
    [({"model": "NL22"}, "NL22"), ({"panelLayout": {}}, "NL73K3")],
)
async def test_unsupported_controller_aborts(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, root: dict[str, Any], model: str
) -> None:
    """Panel models and panel layouts abort with a reason and the model."""
    register_controller(aioclient_mock, root={**load_fixture("get_root.json"), **root}, length={"numLEDs": 10})
    result = await _host_step(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: TOKEN})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unsupported_model"
    assert result["description_placeholders"] == {"model": model}


@pytest.mark.parametrize(
    "host", ["http://192.0.2.1", "192.0.2.1:16021", "192.0.2.1/api", "[::1]:80", "[::1", "[[::1]]", "[::1]x", "::1]", "", "   "]
)
async def test_host_with_scheme_port_or_path_is_rejected(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, host: str
) -> None:
    """Only a bare host is accepted, and nothing is sent to the controller."""
    result = await _host_step(hass, host)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "invalid_host"}
    assert aioclient_mock.call_count == 0


async def test_taken_port_is_refused_on_the_port_field(
    hass: HomeAssistant, mock_controller: AiohttpClientMocker, port_free: AsyncMock
) -> None:
    """A DDP port another program holds keeps the settings step open with port_in_use."""
    port_free.return_value = False
    result = await _submit(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "settings"
    assert result["errors"] == {"port": "port_in_use"}
    assert hass.config_entries.async_entries(DOMAIN) == []

    port_free.return_value = True
    result = await hass.config_entries.flow.async_configure(result["flow_id"], SETTINGS)
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    ("core_host", "core_token"),
    [(None, None), ("192.0.2.99", TOKEN), (HOST, ""), (HOST, None)],
)
async def test_without_a_usable_core_token_the_token_form_comes_first(
    hass: HomeAssistant, mock_controller: AiohttpClientMocker, core_host: str | None, core_token: str | None
) -> None:
    """No core entry, another host, or an empty token: no menu, straight to the token form."""
    if core_host:
        add_core_entry(hass, core_host, core_token)
    result = await _host_step(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "manual_token"


async def test_manual_token_from_the_menu_has_no_suggested_value(
    hass: HomeAssistant, mock_controller: AiohttpClientMocker
) -> None:
    """Choosing to type a token never carries the core token into the form."""
    add_core_entry(hass)
    result = await _host_step(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "manual_token"})
    assert result["step_id"] == "manual_token"
    assert all(k.description is None for k in result["data_schema"].schema)
    assert TOKEN not in str(result)


async def test_typed_token_is_stored_not_the_core_one(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """With a core entry present, a typed token still creates the entry from what was typed."""
    add_core_entry(hass, token="core-token-0123456789")
    register_controller(aioclient_mock)
    result = await _host_step(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "manual_token"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: TOKEN})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], SETTINGS)
    assert result["data"][CONF_TOKEN] == TOKEN


async def test_typed_token_is_trimmed_and_blank_is_refused(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Pasted whitespace around a token is dropped; a blank token is refused without a probe."""
    register_controller(aioclient_mock)
    result = await _host_step(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: "  "})
    assert result["errors"] == {"base": "invalid_auth"}
    assert aioclient_mock.call_count == 0
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: f" {TOKEN}\n"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], SETTINGS)
    assert result["data"][CONF_TOKEN] == TOKEN


async def test_invalid_token_shows_error_and_hides_token(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    """A rejected typed token shows invalid_auth on the token form and never reaches the log."""
    caplog.set_level(logging.DEBUG)
    register_controller(aioclient_mock, root_status=401)
    result = await _host_step(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: TOKEN})
    assert result["step_id"] == "manual_token"
    assert result["errors"] == {"base": "invalid_auth"}
    assert TOKEN not in caplog.text


async def test_unreachable_controller_returns_to_host_form_and_hides_token(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    """A timeout shows cannot_connect on the host form and never reaches the log."""
    caplog.set_level(logging.DEBUG)
    aioclient_mock.get(f"{base_url()}/", exc=TimeoutError)
    result = await _host_step(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: TOKEN})
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "cannot_connect"}
    assert TOKEN not in caplog.text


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
    result = await _submit(hass, host_input)
    assert result["result"].unique_id == unique_id
    assert result["data"][CONF_HOST] == HOST


@pytest.mark.parametrize("host", ["[::1]", "::1"])
async def test_ipv6_is_stored_bare(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, host: str) -> None:
    """Brackets are optional on input and stripped so the UDP sender gets the bare literal."""
    register_controller(aioclient_mock, "[::1]", length={"numLEDs": 10})
    result = await _submit(hass, host)
    assert result["data"][CONF_HOST] == "::1"


async def test_concurrent_flows_create_one_entry(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """Two flows started before any entry exists end with exactly one."""
    first = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    second = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    for flow, step_input in ((first, {CONF_HOST: HOST}), (first, {CONF_TOKEN: TOKEN}), (first, SETTINGS)):
        created = await hass.config_entries.flow.async_configure(flow["flow_id"], step_input)
    assert created["type"] is FlowResultType.CREATE_ENTRY
    # Home Assistant drops the pending flow once the single entry exists.
    with pytest.raises(UnknownFlow):
        await hass.config_entries.flow.async_configure(second["flow_id"], {CONF_HOST: HOST})
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


@pytest.mark.parametrize("port", [0, 65536])
async def test_port_out_of_range_is_rejected(hass: HomeAssistant, mock_controller: AiohttpClientMocker, port: int) -> None:
    """Ports outside 1 to 65535 fail schema validation."""
    result = await _host_step(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: TOKEN})
    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(result["flow_id"], {**SETTINGS, CONF_PORT: port})


@pytest.mark.parametrize(
    ("port", "fps", "stored_fps"),
    [(1, 1, 1), (65535, MAX_FPS_MAX, MAX_FPS_MAX), (4048, 0, 1), (4048, MAX_FPS_MAX + 1, MAX_FPS_MAX)],
)
async def test_limits_are_applied_and_stored_as_int(
    hass: HomeAssistant, mock_controller: AiohttpClientMocker, port: int, fps: int, stored_fps: int
) -> None:
    """Ports are accepted at the edges and FPS is clamped to 1 up to the measured ceiling."""
    result = await _submit(hass, settings={CONF_PORT: port, CONF_MAX_FPS: fps})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][CONF_PORT] == port
    assert type(result["options"][CONF_PORT]) is int
    assert result["options"][CONF_MAX_FPS] == stored_fps
    assert type(result["options"][CONF_MAX_FPS]) is int


async def test_default_fps_is_stored(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """Leaving max FPS at the form default stores the measured default."""
    result = await _submit(hass, settings={CONF_PORT: 4048})
    assert result["options"][CONF_MAX_FPS] == DEFAULT_MAX_FPS


def test_port_in_use_text_is_the_same_in_both_flows() -> None:
    """Home Assistant resolves no cross-section references, so the two texts must be kept equal."""
    strings = json.loads((Path(leafstream.__file__).parent / "translations" / "en.json").read_text())
    assert strings["config"]["error"]["port_in_use"] == strings["options"]["error"]["port_in_use"]
