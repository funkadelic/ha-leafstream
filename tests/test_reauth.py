"""Tests for the reauth flow."""

from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import CONF_HOST_KEYED, CONF_LED_COUNT, CONF_MODEL, DOMAIN

from .conftest import LOCAL, TOKEN, add_entry, base_url, load_fixture, register_controller

NEW_TOKEN = "new-token-9876543210"


@pytest.fixture(autouse=True)
def no_sockets() -> Iterator[None]:
    """Reloads set up without binding the DDP port."""
    with patch("custom_components.leafstream.Bridge.async_start"):
        yield


def register(aioclient_mock: AiohttpClientMocker, token: str = NEW_TOKEN, **kwargs: Any) -> None:
    """The loopback controller answering for a token."""
    kwargs.setdefault("root", load_fixture("get_root.json"))
    register_controller(aioclient_mock, LOCAL, token=token, length={"numLEDs": 3}, **kwargs)


async def test_rejected_token_reauths_and_reloads(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A 401 at setup opens core's reauth issue and flow; an accepted token reloads the entry and clears the issue."""
    register_controller(aioclient_mock, LOCAL, root_status=401)
    entry = add_entry(hass)
    data_before = dict(entry.data)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = [f for f in hass.config_entries.flow.async_progress() if f["context"]["source"] == SOURCE_REAUTH]
    assert len(flows) == 1
    issues = ir.async_get(hass)
    issue_id = f"config_entry_reauth_{DOMAIN}_{entry.entry_id}"
    assert issues.async_get_issue("homeassistant", issue_id) is not None

    register(aioclient_mock)
    result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"], {CONF_TOKEN: NEW_TOKEN})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert dict(entry.data) == {
        **data_before,
        CONF_TOKEN: NEW_TOKEN,
        CONF_HOST_KEYED: False,
        CONF_MODEL: "NL73K3",
        CONF_LED_COUNT: 3,
    }
    assert entry.state is ConfigEntryState.LOADED
    assert issues.async_get_issue("homeassistant", issue_id) is None
    assert not [i for i in issues.issues.values() if i.domain == DOMAIN]
    assert await hass.config_entries.async_unload(entry.entry_id)


async def _start(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, Any]:
    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    return dict(result)


def _suggested(result: dict[str, Any]) -> object:
    return next(iter(result["data_schema"].schema)).description


@pytest.mark.parametrize("core_token", [None, TOKEN])
async def test_no_menu_unless_the_core_token_differs(hass: HomeAssistant, core_token: str | None) -> None:
    """Without a different core token the form comes straight up, empty."""
    if core_token:
        MockConfigEntry(domain="nanoleaf", data={CONF_HOST: LOCAL, CONF_TOKEN: core_token}).add_to_hass(hass)
    result = await _start(hass, add_entry(hass))
    assert _suggested(result) is None
    assert TOKEN not in str(result)


@pytest.mark.parametrize(("status", "reason"), [(200, "reauth_successful"), (401, None)])
async def test_different_core_token_is_offered_but_never_sent(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: int, reason: str | None
) -> None:
    """A different core token is offered as a menu choice; it is used server side and never shown."""
    MockConfigEntry(domain="nanoleaf", data={CONF_HOST: LOCAL, CONF_TOKEN: NEW_TOKEN}).add_to_hass(hass)
    register(aioclient_mock, root_status=status)
    entry = add_entry(hass)
    result = await entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "token_source"
    assert result["menu_options"] == ["core_token", "reauth_confirm"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "core_token"})
    await hass.async_block_till_done()
    assert NEW_TOKEN not in str(result)
    if reason:
        assert result["reason"] == reason
        assert entry.data[CONF_TOKEN] == NEW_TOKEN
        assert await hass.config_entries.async_unload(entry.entry_id)
    else:
        assert result["step_id"] == "reauth_confirm"
        assert result["errors"] == {"base": "invalid_auth"}
        assert entry.data[CONF_TOKEN] == TOKEN


async def test_blank_token_is_refused_without_a_probe(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Whitespace is not a token."""
    result = await _start(hass, add_entry(hass))
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: "  "})
    assert result["errors"] == {"base": "invalid_auth"}
    assert aioclient_mock.call_count == 0


@pytest.mark.parametrize(("kwargs", "error"), [({"root_status": 401}, "invalid_auth"), ({"exc": TimeoutError}, "cannot_connect")])
async def test_bad_token_or_unreachable_keeps_the_entry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, kwargs: dict[str, Any], error: str
) -> None:
    """A refused token or a dead controller re-shows the form and leaves the entry alone."""
    if "exc" in kwargs:
        aioclient_mock.get(f"{base_url(LOCAL, NEW_TOKEN)}/", exc=kwargs["exc"])
    else:
        register(aioclient_mock, **kwargs)
    entry = add_entry(hass)
    result = await _start(hass, entry)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: NEW_TOKEN})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    assert entry.data[CONF_TOKEN] == TOKEN


@pytest.mark.parametrize(
    ("root", "reason"),
    [
        ({"serialNo": "S9999999999"}, "wrong_device"),
        ({"serialNo": None}, "wrong_device"),
        ({"model": "NL22"}, "unsupported_model"),
    ],
)
async def test_other_controller_aborts_and_keeps_the_token(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, root: dict[str, Any], reason: str
) -> None:
    """A token answering for another serial, no serial, or a panel model, aborts without touching the entry."""
    register(aioclient_mock, root={**load_fixture("get_root.json"), **root})
    entry = add_entry(hass)
    result = await _start(hass, entry)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: NEW_TOKEN})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason
    assert entry.data[CONF_TOKEN] == TOKEN


async def test_entry_without_a_serial_reauths_and_keeps_its_unique_id(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A controller reporting no serial has nothing to compare against; the entry stays keyed by its host."""
    register(aioclient_mock, root={**load_fixture("get_root.json"), "serialNo": None})
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: LOCAL, CONF_TOKEN: TOKEN}, unique_id=LOCAL)
    entry.add_to_hass(hass)
    result = await _start(hass, entry)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: NEW_TOKEN})
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_TOKEN] == NEW_TOKEN
    assert entry.unique_id == LOCAL
    assert await hass.config_entries.async_unload(entry.entry_id)
