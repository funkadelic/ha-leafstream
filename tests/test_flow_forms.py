"""Tests for what the config, reauth and reconfigure flows show and carry."""

from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import CONF_MAX_FPS, DOMAIN

from .conftest import HOST, LOCAL, TOKEN, add_entry, base_url, load_fixture, register_controller

NEW_TOKEN = "new-token-9876543210"


@pytest.fixture(autouse=True)
def no_sockets() -> Iterator[None]:
    """Entries set up in these tests never bind the DDP port."""
    with patch("custom_components.leafstream.Bridge.async_start"):
        yield


def _suggested(result: Any) -> dict[str, Any]:
    return {str(k): k.description["suggested_value"] for k in result["data_schema"].schema if k.description}


async def _user_flow(hass: HomeAssistant, host: str = HOST) -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    return await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: host})


async def test_host_and_token_forms_are_not_the_last_step(hass: HomeAssistant) -> None:
    """The host and token forms offer Next, not Submit, and the first token form shows no error."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert (result["step_id"], result["last_step"]) == ("user", False)

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: "http://192.0.2.10"})
    assert (result["step_id"], result["last_step"]) == ("user", False)
    assert result["errors"] == {"base": "invalid_host"}
    assert _suggested(result) == {CONF_HOST: "http://192.0.2.10"}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: HOST})
    assert (result["step_id"], result["last_step"]) == ("manual_token", False)
    assert result["errors"] == {}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: " "})
    assert (result["step_id"], result["last_step"]) == ("manual_token", False)
    assert result["errors"] == {"base": "invalid_auth"}


async def test_port_in_use_keeps_what_was_typed(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A refused DDP port re-shows the settings form with the submitted values."""
    register_controller(aioclient_mock)
    result = await _user_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: TOKEN})
    assert result["step_id"] == "settings"

    taken = AsyncMock(return_value=False)
    with patch("custom_components.leafstream.config_flow.port_free", taken):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PORT: 4049, CONF_MAX_FPS: 15})

    taken.assert_awaited_once_with(4049)
    assert result["errors"] == {CONF_PORT: "port_in_use"}
    assert _suggested(result) == {CONF_PORT: 4049, CONF_MAX_FPS: 15}


async def test_other_domains_never_offer_their_token(hass: HomeAssistant) -> None:
    """Only the core Nanoleaf integration's token is offered; another domain's entry for the same host is not."""
    MockConfigEntry(domain="other", data={CONF_HOST: HOST, CONF_TOKEN: TOKEN}).add_to_hass(hass)
    result = await _user_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "manual_token"


async def test_a_vanished_core_token_lands_on_invalid_auth(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A core entry that loses its token between the menu and the pick is probed with an empty token."""
    core = MockConfigEntry(domain="nanoleaf", data={CONF_HOST: HOST, CONF_TOKEN: TOKEN})
    core.add_to_hass(hass)
    aioclient_mock.get(f"{base_url(HOST, '')}/", status=401)
    result = await _user_flow(hass)
    assert result["step_id"] == "token_source"

    hass.config_entries.async_update_entry(core, data={CONF_HOST: HOST})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "core_token"})

    assert result["step_id"] == "manual_token"
    assert result["errors"] == {"base": "invalid_auth"}


async def test_a_vanished_core_token_on_reauth_lands_on_invalid_auth(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The same race during reauth re-shows the token form."""
    core = MockConfigEntry(domain="nanoleaf", data={CONF_HOST: LOCAL, CONF_TOKEN: NEW_TOKEN})
    core.add_to_hass(hass)
    aioclient_mock.get(f"{base_url(LOCAL, '')}/", status=401)
    result = await add_entry(hass, port=4048).start_reauth_flow(hass)
    assert result["step_id"] == "token_source"

    hass.config_entries.async_update_entry(core, data={CONF_HOST: LOCAL})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "core_token"})

    assert result["step_id"] == "reauth_confirm"
    assert result["errors"] == {"base": "invalid_auth"}


@pytest.mark.parametrize("flow", ["reauth", "reconfigure"])
async def test_panel_model_abort_names_the_model(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, flow: str) -> None:
    """A controller that turns out to be a panel model aborts with its model in the placeholders."""
    register_controller(aioclient_mock, LOCAL, token=NEW_TOKEN, root={**load_fixture("get_root.json"), "model": "NL22"})
    entry = add_entry(hass, port=4048)
    start = entry.start_reauth_flow if flow == "reauth" else entry.start_reconfigure_flow
    result = await start(hass)
    user_input = {CONF_TOKEN: NEW_TOKEN} if flow == "reauth" else {CONF_HOST: LOCAL, CONF_TOKEN: NEW_TOKEN}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unsupported_model"
    assert result["description_placeholders"] == {"model": "NL22"}
