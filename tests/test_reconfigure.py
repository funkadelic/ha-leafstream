"""Tests for the reconfigure flow."""

from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import CONF_LED_COUNT, CONF_MODEL, DOMAIN

from .conftest import HOST, LOCAL, SERIAL, TOKEN, add_entry, base_url, load_fixture, register_controller

NEW_TOKEN = "new-token-9876543210"
NO_SERIAL = {**load_fixture("get_root.json"), "serialNo": None}


@pytest.fixture(autouse=True)
def no_sockets() -> Iterator[None]:
    """Reloads set up without binding the DDP port."""
    with patch("custom_components.leafstream.Bridge.async_start"):
        yield


def register(aioclient_mock: AiohttpClientMocker, host: str = HOST, token: str = TOKEN, **kwargs: Any) -> None:
    kwargs.setdefault("root", load_fixture("get_root.json"))
    register_controller(aioclient_mock, host, token=token, length={"numLEDs": 3}, **kwargs)


async def _reconfigure(hass: HomeAssistant, entry: MockConfigEntry, user_input: dict[str, Any]) -> dict[str, Any]:
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input)
    await hass.async_block_till_done()
    return dict(result)


async def test_form_suggests_the_host_and_never_the_token(hass: HomeAssistant) -> None:
    """Only the stored host is pre-filled; the stored token appears nowhere in the form."""
    with patch("homeassistant.data_entry_flow.report_usage") as report:
        result = await add_entry(hass).start_reconfigure_flow(hass)
    report.assert_not_called()
    assert result["step_id"] == "reconfigure"
    schema = {str(k): k for k in result["data_schema"].schema}
    assert set(schema) == {CONF_HOST, CONF_TOKEN}
    assert schema[CONF_HOST].description == {"suggested_value": LOCAL}
    assert schema[CONF_TOKEN].description is None
    assert TOKEN not in str(result)


async def test_new_host_keeps_token_unique_id_and_entities(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Moving to a new address of the same controller keeps the token, the unique id and the entities."""
    register(aioclient_mock, LOCAL)
    register(aioclient_mock)
    entry = add_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    switch_ids = {e.unique_id for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)}

    result = await _reconfigure(hass, entry, {CONF_HOST: HOST, CONF_TOKEN: ""})

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == HOST
    assert entry.data[CONF_TOKEN] == TOKEN
    assert entry.unique_id == SERIAL
    assert entry.state is ConfigEntryState.LOADED
    assert switch_ids == {
        f"{SERIAL}_{key}"
        for key in ("paused", "streaming", "wled", "frames_per_second", "error_count", "led_count", "led_offset")
    }
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert {e.unique_id for e in entities} == switch_ids
    assert all(hass.states.get(e.entity_id) is not None for e in entities)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_new_token_replaces_the_stored_one(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A typed token is stored."""
    register(aioclient_mock, LOCAL, NEW_TOKEN)
    entry = add_entry(hass)
    result = await _reconfigure(hass, entry, {CONF_HOST: LOCAL, CONF_TOKEN: NEW_TOKEN})
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_TOKEN] == NEW_TOKEN
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_the_probed_model_and_led_count_replace_the_stored_ones(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A host-keyed entry moved to a different controller takes that controller's model and LED count."""
    register_controller(aioclient_mock, HOST, root={**NO_SERIAL, "model": "NL81K1"}, length={"numLEDs": 7})
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: LOCAL, CONF_TOKEN: TOKEN, CONF_MODEL: "NL73K3", CONF_LED_COUNT: 3},
        unique_id=LOCAL,
    )
    entry.add_to_hass(hass)
    assert (await _reconfigure(hass, entry, {CONF_HOST: HOST}))["reason"] == "reconfigure_successful"
    assert (entry.data[CONF_MODEL], entry.data[CONF_LED_COUNT]) == ("NL81K1", 7)
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(("serial", "reason"), [("S9999999999", "wrong_device"), (None, "no_serial")])
async def test_other_controller_aborts_and_changes_nothing(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, serial: str | None, reason: str
) -> None:
    """A host whose controller reports another serial, or none, aborts without changing the entry."""
    register(aioclient_mock, root={**load_fixture("get_root.json"), "serialNo": serial})
    entry = add_entry(hass)
    data_before = dict(entry.data)
    result = await _reconfigure(hass, entry, {CONF_HOST: HOST})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason
    assert dict(entry.data) == data_before


async def test_entry_without_a_serial_moves_twice_and_keeps_its_unique_id(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """An entry keyed by its first host can move, and move again, without being re-keyed."""
    register(aioclient_mock, root=NO_SERIAL)
    register(aioclient_mock, "192.0.2.20", root=NO_SERIAL)
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: LOCAL, CONF_TOKEN: TOKEN}, unique_id=LOCAL)
    entry.add_to_hass(hass)
    for host in (HOST, "192.0.2.20"):
        result = await _reconfigure(hass, entry, {CONF_HOST: host})
        assert result["reason"] == "reconfigure_successful"
        assert entry.data[CONF_HOST] == host
        assert entry.unique_id == LOCAL
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_moved_host_keyed_entry_survives_a_serial_appearing(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """An entry keyed by its first host stays host-keyed after a move, so a later serial is not a mismatch."""
    register(aioclient_mock, root=NO_SERIAL)
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: LOCAL, CONF_TOKEN: TOKEN}, unique_id=LOCAL)
    entry.add_to_hass(hass)
    assert (await _reconfigure(hass, entry, {CONF_HOST: HOST}))["reason"] == "reconfigure_successful"
    aioclient_mock.clear_requests()
    register(aioclient_mock)
    result = await _reconfigure(hass, entry, {CONF_HOST: HOST})
    assert result["reason"] == "reconfigure_successful"
    assert entry.unique_id == LOCAL
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    ("user_input", "error"),
    [
        ({CONF_HOST: "http://192.0.2.10"}, "invalid_host"),
        ({CONF_HOST: HOST, CONF_TOKEN: NEW_TOKEN}, "invalid_auth"),
        ({CONF_HOST: "192.0.2.30"}, "cannot_connect"),
    ],
)
async def test_bad_input_reshows_the_form(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, user_input: dict[str, Any], error: str
) -> None:
    """A bad host, a refused token or a dead controller re-shows the form with the typed host and no token."""
    register(aioclient_mock, token=NEW_TOKEN, root_status=401)
    aioclient_mock.get(f"{base_url('192.0.2.30')}/", exc=TimeoutError)
    entry = add_entry(hass)
    result = await _reconfigure(hass, entry, user_input)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    schema = {str(k): k for k in result["data_schema"].schema}
    assert schema[CONF_HOST].description == {"suggested_value": user_input[CONF_HOST]}
    assert TOKEN not in str(result)
    assert entry.data[CONF_HOST] == LOCAL
