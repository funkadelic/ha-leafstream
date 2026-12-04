"""Tests for the integration lifecycle."""

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream import LeafstreamRuntime
from custom_components.leafstream.const import CONF_MAX_FPS, DOMAIN

from .conftest import HOST, TOKEN, base_url, load_fixture, register_controller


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


def _entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: HOST, CONF_TOKEN: TOKEN, CONF_PORT: 4048, CONF_MAX_FPS: 20})
    entry.add_to_hass(hass)
    return entry


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = _entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_rejected_token_ends_in_setup_error(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A 401 from the controller is an auth failure."""
    register_controller(aioclient_mock, root_status=401)
    assert (await _setup(hass)).state is ConfigEntryState.SETUP_ERROR


async def test_unreachable_controller_retries(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    """A timeout retries, and the token stays out of the log."""
    aioclient_mock.get(f"{base_url()}/", exc=TimeoutError)
    assert (await _setup(hass)).state is ConfigEntryState.SETUP_RETRY
    assert TOKEN not in caplog.text


async def test_zero_leds_retries(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A controller with no lights is retried, not failed."""
    register_controller(aioclient_mock, root=load_fixture("get_root.json"), length={"numLEDs": 0})
    assert (await _setup(hass)).state is ConfigEntryState.SETUP_RETRY


async def test_panel_model_ends_in_setup_error(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A panel-API controller cannot be driven."""
    register_controller(aioclient_mock, root={**load_fixture("get_root.json"), "model": "NL22"})
    assert (await _setup(hass)).state is ConfigEntryState.SETUP_ERROR


@pytest.mark.parametrize(
    ("model", "warned"),
    [("NL73K3", False), ("NL71K1", True), ("NX0000", True)],
)
async def test_untested_or_unknown_model_warns_once(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
    model: str,
    warned: bool,
) -> None:
    """Only a model outside the tested set logs a warning, and it names the model."""
    register_controller(aioclient_mock, root={**load_fixture("get_root.json"), "model": model}, length={"numLEDs": 10})
    assert (await _setup(hass)).state is ConfigEntryState.LOADED
    warnings = [r for r in caplog.records if r.levelname == "WARNING" and model in r.getMessage()]
    assert len(warnings) == int(warned)
