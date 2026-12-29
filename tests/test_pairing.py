"""Tests for requesting a token from a Nanoleaf controller in pairing mode."""

import logging
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import CONF_MAX_FPS, DOMAIN

from .conftest import LOCAL, TOKEN, add_entry, base_url, calls, pick, register_controller

NEW_TOKEN = "Paired0123456789abcdefABCDEF4321"
NEW_URL = base_url(LOCAL, "new")


@pytest.fixture(autouse=True)
def no_sockets() -> Iterator[None]:
    """Nothing here binds the DDP port."""
    with (
        patch("custom_components.leafstream.Bridge.async_start"),
        patch("custom_components.leafstream.config_flow.port_free", AsyncMock(return_value=True)),
    ):
        yield


async def _pair_form(hass: HomeAssistant, entry: MockConfigEntry | None) -> dict[str, Any]:
    """The pairing form, from reauth when an entry is given and from setup otherwise."""
    if entry:
        result = await entry.start_reauth_flow(hass)
        assert result["menu_options"] == ["pair", "reauth_confirm"]
    else:
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: LOCAL})
        assert result["menu_options"] == ["pair", "manual_token"]
    return await pick(hass, result, "pair")


async def _submit(hass: HomeAssistant, result: dict[str, Any], user_input: dict[str, Any] | None = None) -> dict[str, Any]:
    return dict(await hass.config_entries.flow.async_configure(result["flow_id"], user_input or {}))


async def test_setup_pairs_and_stores_the_new_token(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    """Nothing is requested until Submit; then the new token is checked, stored and never logged or shown."""
    caplog.set_level(logging.DEBUG)
    aioclient_mock.post(NEW_URL, json={"auth_token": NEW_TOKEN})
    register_controller(aioclient_mock, LOCAL, token=NEW_TOKEN)
    result = await _pair_form(hass, None)
    assert (result["type"], result["step_id"], result["last_step"]) == (FlowResultType.FORM, "pair", False)
    assert result["errors"] == {}
    assert aioclient_mock.call_count == 0

    result = await _submit(hass, result)
    assert result["step_id"] == "settings"
    assert NEW_TOKEN not in str(result)
    result = await _submit(hass, result, {CONF_MAX_FPS: 20})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_TOKEN] == NEW_TOKEN
    assert calls(aioclient_mock, "POST", "/api/v1/new") == 1
    assert NEW_TOKEN not in caplog.text


async def test_reauth_pairs_and_updates_the_entry(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Pairing again during reauth replaces the stored token."""
    aioclient_mock.post(NEW_URL, json={"auth_token": NEW_TOKEN})
    register_controller(aioclient_mock, LOCAL, token=NEW_TOKEN)
    entry = add_entry(hass)
    result = await _pair_form(hass, entry)
    assert result["last_step"] is True
    result = await _submit(hass, result)
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_TOKEN] == NEW_TOKEN
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("reauth", [False, True])
@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ({"status": 403}, "not_pairing"),
        ({"status": 401}, "not_pairing"),
        ({"status": 500}, "cannot_connect"),
        ({"exc": aiohttp.ClientError()}, "cannot_connect"),
        ({"json": []}, "cannot_connect"),
        ({"json": {}}, "cannot_connect"),
        ({"json": {"auth_token": 5}}, "cannot_connect"),
        ({"json": {"auth_token": ""}}, "cannot_connect"),
        ({"json": {"auth_token": "../../x"}}, "cannot_connect"),
        ({"json": {"auth_token": "t\u00f6ken"}}, "cannot_connect"),
    ],
)
async def test_a_refused_or_bad_answer_keeps_the_form_open(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, reauth: bool, answer: dict[str, Any], error: str
) -> None:
    """No pairing mode, no answer or an unusable token re-shows the form, sends nothing else and keeps the entry."""
    aioclient_mock.post(NEW_URL, **answer)
    entry = add_entry(hass) if reauth else None
    result = await _submit(hass, await _pair_form(hass, entry))
    assert (result["type"], result["step_id"]) == (FlowResultType.FORM, "pair")
    assert result["errors"] == {"base": error}
    assert aioclient_mock.call_count == 1
    assert entry is None or entry.data[CONF_TOKEN] == TOKEN


async def test_submit_works_after_pairing_mode_was_missed(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A 403 is recoverable: tapping Connect to API and submitting again goes on to the settings."""
    aioclient_mock.post(NEW_URL, status=403)
    result = await _submit(hass, await _pair_form(hass, None))
    aioclient_mock.clear_requests()
    aioclient_mock.post(NEW_URL, json={"auth_token": NEW_TOKEN})
    register_controller(aioclient_mock, LOCAL, token=NEW_TOKEN)
    assert (await _submit(hass, result))["step_id"] == "settings"


async def test_reauth_keeps_the_entry_when_the_controller_drops_after_pairing(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A controller that pairs and then stops answering leaves the stored token alone."""
    aioclient_mock.post(NEW_URL, json={"auth_token": NEW_TOKEN})
    aioclient_mock.get(f"{base_url(LOCAL, NEW_TOKEN)}/", exc=TimeoutError)
    entry = add_entry(hass)
    result = await _submit(hass, await _pair_form(hass, entry))
    assert result["step_id"] == "pair"
    assert result["errors"] == {"base": "cannot_connect"}
    assert entry.data[CONF_TOKEN] == TOKEN
