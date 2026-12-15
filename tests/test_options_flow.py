"""Tests for the Configure screen."""

import asyncio
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import LED_OFFSET_MAX
from custom_components.leafstream.flow_common import port_free
from custom_components.leafstream.udp import open_listener

from .conftest import ddp_port, free_udp_port
from .test_bridge import BLUE, GREEN, RED, arrives, ddp, ext, load, receiver, send_ddp

__all__ = ["receiver"]
pytestmark = pytest.mark.usefixtures("socket_enabled")


def suggested(result: Any) -> dict[str, Any]:
    return {str(k): k.description["suggested_value"] for k in result["data_schema"].schema if k.description}


async def test_max_fps_change_reloads_and_unchanged_does_not(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A new rate reloads the entry and the new bridge paces at it; the same values reload nothing."""
    entry = await load(hass, aioclient_mock, transition=3)

    with patch("homeassistant.data_entry_flow.report_usage") as report:
        result = await hass.config_entries.options.async_init(entry.entry_id)
    report.assert_not_called()
    assert result["type"] is FlowResultType.FORM
    assert suggested(result) == {"max_fps": 20, "transition": 3, "led_offset": 0}

    first = entry.runtime_data.bridge
    form = {"max_fps": 10, "transition": 3, "led_offset": 0}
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


async def test_source_ip_is_validated_trimmed_and_clearable(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A bad address shows invalid_source_ip and saves nothing; a padded one is stored trimmed; clearing removes it."""
    entry = await load(hass, aioclient_mock)
    base = {"max_fps": 20, "transition": 0}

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


async def test_saving_drops_legacy_port_and_gamma_options(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A port or gamma stored by an older version is not written back when the options are saved."""
    entry = await load(hass, aioclient_mock, options={"port": 5000, "gamma": 2.2, "max_fps": 20, "transition": 0})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"max_fps": 10, "transition": 0})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert "port" not in entry.options
    assert "gamma" not in entry.options
    assert entry.options["max_fps"] == 10
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_new_led_offset_plays_the_new_slice(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """Saving an offset reloads the entry and its next frame plays LEDs from that offset."""
    entry = await load(hass, aioclient_mock)
    first = entry.runtime_data.bridge
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"max_fps": 20, "transition": 0, "led_offset": 1}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["led_offset"] == 1
    assert entry.runtime_data.bridge is not first

    await send_ddp(ddp_port(), ddp(RED, GREEN, BLUE, RED))
    assert await arrives(receiver) == ext((0, GREEN), (1, BLUE), (2, RED))
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(("typed", "stored"), [(-4, 0), (1_000_000, LED_OFFSET_MAX), (12.0, 12)])
async def test_an_out_of_range_offset_is_clamped_not_refused(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, typed: float, stored: int
) -> None:
    """A typed offset outside 0 to the maximum is stored clamped, as an int, with no form error."""
    entry = await load(hass, aioclient_mock)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"max_fps": 20, "transition": 0, "led_offset": typed}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["led_offset"] == stored
    assert type(entry.options["led_offset"]) is int
    assert await hass.config_entries.async_unload(entry.entry_id)
