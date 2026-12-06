"""Tests for the Configure screen."""

from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from .test_bridge import load

pytestmark = pytest.mark.usefixtures("socket_enabled")


def suggested(result: Any) -> dict[str, Any]:
    return {str(k): k.description["suggested_value"] for k in result["data_schema"].schema if k.description}


async def test_max_fps_change_reloads_and_unchanged_does_not(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A new rate reloads the entry and the new bridge paces at it; the same values reload nothing."""
    entry = await load(hass, aioclient_mock, transition=3)
    port = entry.data[CONF_PORT]

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert suggested(result) == {"max_fps": 20, "port": port, "transition": 3}

    first = entry.runtime_data.bridge
    form = {"max_fps": 10, "port": port, "transition": 3}
    result = await hass.config_entries.options.async_configure(result["flow_id"], form)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.state is ConfigEntryState.LOADED
    second = entry.runtime_data.bridge
    assert second is not first
    assert second._pacer._interval == pytest.approx(0.1)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(result["flow_id"], form)
    await hass.async_block_till_done()
    assert entry.runtime_data.bridge is second

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
