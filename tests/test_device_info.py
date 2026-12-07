"""Tests for the controller device the entities sit on."""

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import CONF_MODEL, DOMAIN

from .conftest import LOCAL, SERIAL, add_entry, register_controller

pytestmark = pytest.mark.usefixtures("socket_enabled")


async def test_the_device_carries_the_vendor_model_and_title(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The registry names Nanoleaf as manufacturer, the stored model, and the entry title, and follows a rename."""
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": 3})
    entry = add_entry(hass)
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_MODEL: "NL73K3"}, title="Garden lights")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, SERIAL), entry.entry_id)
    assert device is not None
    assert (device.manufacturer, device.model, device.name) == ("Nanoleaf", "NL73K3", "Garden lights")

    hass.config_entries.async_update_entry(entry, title="Porch lights")
    assert await hass.config_entries.async_reload(entry.entry_id)
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, SERIAL), entry.entry_id)
    assert device is not None
    assert device.name == "Porch lights"
    assert await hass.config_entries.async_unload(entry.entry_id)
