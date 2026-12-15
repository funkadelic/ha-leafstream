"""Tests for the LED layout Repairs issue."""

import asyncio

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import CONF_LED_OFFSET, DOMAIN
from custom_components.leafstream.layout import README_LAYOUT_URL

from .test_multi_entry import add_two, controllers

pytestmark = pytest.mark.usefixtures("socket_enabled")
__all__ = ["controllers"]


def layout_issues(hass: HomeAssistant) -> list[ir.IssueEntry]:
    """The layout issues in the registry."""
    issues = ir.async_get(hass).issues
    return [i for (domain, issue_id), i in issues.items() if domain == DOMAIN and issue_id.startswith("layout_")]


async def test_overlapping_entries_raise_one_issue_and_a_corrected_offset_clears_it(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, controllers: asyncio.Queue[tuple[bytes, int]]
) -> None:
    """Both titles and ranges are listed; moving the second range and reloading clears the issue."""
    first, second = add_two(hass, aioclient_mock)
    hass.config_entries.async_update_entry(first, title="Porch")
    hass.config_entries.async_update_entry(second, title="Garage")
    await hass.config_entries.async_setup(first.entry_id)
    await hass.async_block_till_done()

    (found,) = layout_issues(hass)
    assert found.translation_key == "layout"
    assert found.learn_more_url == README_LAYOUT_URL
    assert found.is_persistent is False
    assert found.translation_placeholders == {"ranges": "- Garage: 0-2\n- Porch: 0-2"}

    hass.config_entries.async_update_entry(second, options={CONF_LED_OFFSET: 3})
    assert await hass.config_entries.async_reload(second.entry_id)
    await hass.async_block_till_done()
    assert layout_issues(hass) == []

    for entry in (first, second):
        assert await hass.config_entries.async_unload(entry.entry_id)
