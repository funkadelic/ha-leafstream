"""Tests for what the config, reauth and reconfigure flows show and carry."""

from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import CONF_LED_COUNT, CONF_LED_OFFSET, CONF_MAX_FPS, DOMAIN, LED_OFFSET_MAX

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
    """A refused UDP 4048 re-shows the settings form with the submitted values."""
    register_controller(aioclient_mock)
    result = await _user_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: TOKEN})
    assert result["step_id"] == "settings"

    taken = AsyncMock(return_value=False)
    with patch("custom_components.leafstream.config_flow.port_free", taken):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_MAX_FPS: 15})

    taken.assert_awaited_once_with(4048)
    assert result["errors"] == {"base": "port_in_use"}
    assert _suggested(result) == {CONF_MAX_FPS: 15}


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
    result = await add_entry(hass).start_reauth_flow(hass)
    assert result["step_id"] == "token_source"

    hass.config_entries.async_update_entry(core, data={CONF_HOST: LOCAL})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "core_token"})

    assert result["step_id"] == "reauth_confirm"
    assert result["errors"] == {"base": "invalid_auth"}


@pytest.mark.parametrize("flow", ["reauth", "reconfigure"])
async def test_panel_model_abort_names_the_model(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, flow: str) -> None:
    """A controller that turns out to be a panel model aborts with its model in the placeholders."""
    register_controller(aioclient_mock, LOCAL, token=NEW_TOKEN, root={**load_fixture("get_root.json"), "model": "NL22"})
    entry = add_entry(hass)
    start = entry.start_reauth_flow if flow == "reauth" else entry.start_reconfigure_flow
    result = await start(hass)
    user_input = {CONF_TOKEN: NEW_TOKEN} if flow == "reauth" else {CONF_HOST: LOCAL, CONF_TOKEN: NEW_TOKEN}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unsupported_model"
    assert result["description_placeholders"] == {"model": "NL22"}


def other_entry(
    hass: HomeAssistant, n: int, led_count: int | None, *, disabled: bool = False, offset: int | None = None
) -> MockConfigEntry:
    """A Leafstream entry for another controller; its host is never answered."""
    data = {CONF_HOST: f"192.0.2.2{n}"} | ({} if led_count is None else {CONF_LED_COUNT: led_count})
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=data,
        options={} if offset is None else {CONF_LED_OFFSET: offset},
        unique_id=f"OTHER{n}",
        disabled_by=ConfigEntryDisabler.USER if disabled else None,
    )
    entry.add_to_hass(hass)
    return entry


async def _settings_form(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> dict[str, Any]:
    register_controller(aioclient_mock)
    result = await _user_flow(hass)
    return await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: TOKEN})


async def test_the_first_controller_has_no_offset_field_and_gets_offset_0(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """With no Leafstream entry the settings form asks only for max FPS and the entry stores offset 0."""
    result = await _settings_form(hass, aioclient_mock)
    assert result["step_id"] == "settings"
    assert [str(k) for k in result["data_schema"].schema] == [CONF_MAX_FPS]

    with patch("custom_components.leafstream.config_flow.port_free", AsyncMock(return_value=True)):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_MAX_FPS: 20})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][CONF_LED_OFFSET] == 0


async def test_a_later_controller_is_prefilled_with_the_other_entries_counts(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The offset is the plain sum of every entry's LED count, disabled or missing counts and stored offsets aside."""
    other_entry(hass, 1, 10, offset=50)
    other_entry(hass, 2, 5, disabled=True)
    other_entry(hass, 3, None)
    result = await _settings_form(hass, aioclient_mock)
    assert result["step_id"] == "settings"
    assert [str(k) for k in result["data_schema"].schema] == [CONF_MAX_FPS, CONF_LED_OFFSET]
    assert _suggested(result) == {CONF_LED_OFFSET: 15}
    assert not [call for call in aioclient_mock.mock_calls if "192.0.2.2" in str(call[1])]
    hass.config_entries.flow.async_abort(result["flow_id"])


@pytest.mark.parametrize(("typed", "stored"), [(-4, 0), (1_000_000, LED_OFFSET_MAX), (12.0, 12)])
async def test_a_typed_offset_is_clamped_and_overlap_is_accepted(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, typed: float, stored: int
) -> None:
    """Any typed offset is accepted, clamped to 0 to the maximum and stored as an int, even over another range."""
    other_entry(hass, 1, 3, disabled=True)
    result = await _settings_form(hass, aioclient_mock)
    with patch("custom_components.leafstream.config_flow.port_free", AsyncMock(return_value=True)):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_MAX_FPS: 20, CONF_LED_OFFSET: typed})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][CONF_LED_OFFSET] == stored
    assert type(result["options"][CONF_LED_OFFSET]) is int
