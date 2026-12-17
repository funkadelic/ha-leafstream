"""Tests for the controller device the entities sit on."""

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream import async_remove_config_entry_device
from custom_components.leafstream.const import DOMAIN

from .conftest import LOCAL, SERIAL, add_entry, load_fixture, register_controller

pytestmark = pytest.mark.usefixtures("socket_enabled")


async def test_the_device_carries_the_vendor_model_and_title(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The registry names Nanoleaf as manufacturer, the live model, and the entry title, and follows a rename."""
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": 3})
    entry = add_entry(hass)
    hass.config_entries.async_update_entry(entry, data={**entry.data, "model": "NL00K0"}, title="Garden lights")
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


@pytest.mark.parametrize(("raw", "shown"), [(" NL71K1 ", "NL71K1"), ("", None)])
async def test_the_device_model_is_the_stripped_live_read(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, raw: str, shown: str | None
) -> None:
    """The model is whatever GET / reported at this load, stripped; an empty one shows no model."""
    register_controller(aioclient_mock, LOCAL, root={**load_fixture("get_root.json"), "model": raw}, length={"numLEDs": 3})
    entry = add_entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, SERIAL), entry.entry_id)
    assert device is not None
    assert device.model == shown
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_the_device_shows_the_controllers_serial_firmware_and_hardware_version(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The registry holds the serial, firmware and hardware version GET / reported at setup."""
    register_controller(aioclient_mock, LOCAL, root=load_fixture("get_root.json"), length={"numLEDs": 3})
    entry = add_entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, SERIAL), entry.entry_id)
    assert device is not None
    assert (device.serial_number, device.sw_version, device.hw_version) == ("S0000000000", "5.2.59", "1.2.0")
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_only_a_stale_device_can_be_deleted(hass: HomeAssistant) -> None:
    """A device keyed by the entry id from before the entry had a unique id is deletable; the live one is not."""
    entry = add_entry(hass)
    registry = dr.async_get(hass)
    live = registry.async_get_or_create(config_entry_id=entry.entry_id, identifiers={(DOMAIN, SERIAL)})
    stale = registry.async_get_or_create(config_entry_id=entry.entry_id, identifiers={(DOMAIN, entry.entry_id)})

    assert not await async_remove_config_entry_device(hass, entry, live)
    assert await async_remove_config_entry_device(hass, entry, stale)


async def test_without_a_unique_id_the_entry_id_device_is_the_live_one(hass: HomeAssistant) -> None:
    """An entry with no unique id keys its live device by the entry id, so only other devices are deletable."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=None)
    entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    live = registry.async_get_or_create(config_entry_id=entry.entry_id, identifiers={(DOMAIN, entry.entry_id)})
    other = registry.async_get_or_create(config_entry_id=entry.entry_id, identifiers={(DOMAIN, SERIAL)})

    assert not await async_remove_config_entry_device(hass, entry, live)
    assert await async_remove_config_entry_device(hass, entry, other)
