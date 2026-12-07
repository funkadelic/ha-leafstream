"""Tests for the Configure screen."""

from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.flow_common import port_free
from custom_components.leafstream.udp import open_listener

from .conftest import free_udp_port
from .test_bridge import load

pytestmark = pytest.mark.usefixtures("socket_enabled")


def suggested(result: Any) -> dict[str, Any]:
    return {str(k): k.description["suggested_value"] for k in result["data_schema"].schema if k.description}


async def test_max_fps_change_reloads_and_unchanged_does_not(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A new rate reloads the entry and the new bridge paces at it; the same values reload nothing."""
    entry = await load(hass, aioclient_mock, transition=3)
    port = entry.data[CONF_PORT]

    with patch("homeassistant.data_entry_flow.report_usage") as report:
        result = await hass.config_entries.options.async_init(entry.entry_id)
    report.assert_not_called()
    assert result["type"] is FlowResultType.FORM
    assert suggested(result) == {"max_fps": 20, "port": port, "transition": 3, "gamma": 1.0}

    first = entry.runtime_data.bridge
    form = {"max_fps": 10, "port": port, "transition": 3, "gamma": 1.0}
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


async def test_port_free_reports_a_held_port_and_releases_a_free_one() -> None:
    """A held port is not free; probing a free port leaves it free."""
    port = free_udp_port()
    holder = await open_listener(port, lambda data, addr: None)
    assert not await port_free(port)
    await holder.close()
    assert await port_free(port)
    assert await port_free(port)


async def test_taken_port_is_refused_and_unchanged_port_saves(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A changed port another socket holds shows port_in_use and saves nothing; the current port saves."""
    entry = await load(hass, aioclient_mock)
    bridge = entry.runtime_data.bridge
    taken = free_udp_port()
    holder = await open_listener(taken, lambda data, addr: None)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    form = {"max_fps": 20, "port": taken, "transition": 0, "gamma": 1.0}
    result = await hass.config_entries.options.async_configure(result["flow_id"], form)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"port": "port_in_use"}
    assert entry.options == {}
    await hass.async_block_till_done()
    assert entry.runtime_data.bridge is bridge

    result = await hass.config_entries.options.async_configure(result["flow_id"], {**form, "port": entry.data[CONF_PORT]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await holder.close()
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_unchanged_port_of_an_unloaded_entry_is_probed(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """With no bridge holding the port, a port another program took is refused even when unchanged."""
    entry = await load(hass, aioclient_mock)
    assert await hass.config_entries.async_unload(entry.entry_id)
    holder = await open_listener(entry.data[CONF_PORT], lambda data, addr: None)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    form = {"max_fps": 20, "port": entry.data[CONF_PORT], "transition": 0, "gamma": 1.0}
    result = await hass.config_entries.options.async_configure(result["flow_id"], form)
    assert result["errors"] == {"port": "port_in_use"}
    await holder.close()


async def test_source_ip_is_validated_trimmed_and_clearable(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A bad address shows invalid_source_ip and saves nothing; a padded one is stored trimmed; clearing removes it."""
    entry = await load(hass, aioclient_mock)
    base = {"max_fps": 20, "port": entry.data[CONF_PORT], "transition": 0, "gamma": 1.0}

    result = await hass.config_entries.options.async_init(entry.entry_id)
    for bad in ("not-an-ip", "192.168.1.300", "::1"):
        result = await hass.config_entries.options.async_configure(result["flow_id"], {**base, "source_ip": bad})
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"source_ip": "invalid_source_ip"}
        assert suggested(result)["source_ip"] == bad
    assert entry.options == {}

    result = await hass.config_entries.options.async_configure(result["flow_id"], {**base, "source_ip": " 192.0.2.5 "})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["source_ip"] == "192.0.2.5"

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert suggested(result)["source_ip"] == "192.0.2.5"
    result = await hass.config_entries.options.async_configure(result["flow_id"], base)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert "source_ip" not in entry.options
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_gamma_is_stored_rounded_to_one_decimal(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The form seeds gamma 1.0 and saves 2.26 as 2.3."""
    entry = await load(hass, aioclient_mock)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert suggested(result)["gamma"] == 1.0
    form = {"max_fps": 20, "port": entry.data[CONF_PORT], "transition": 0, "gamma": 2.26}
    result = await hass.config_entries.options.async_configure(result["flow_id"], form)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["gamma"] == 2.3
    assert await hass.config_entries.async_unload(entry.entry_id)
