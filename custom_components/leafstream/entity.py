"""Shared base for leafstream entities."""

from typing import TYPE_CHECKING

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import CONF_MODEL, DOMAIN

if TYPE_CHECKING:
    from . import LeafstreamConfigEntry


def controller_id(entry: LeafstreamConfigEntry) -> str:
    """The live device's identifier: the controller's serial (or host), else the entry id."""
    return entry.unique_id or entry.entry_id


class LeafstreamEntity(Entity):
    """An entity on the controller's device."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: LeafstreamConfigEntry, key: str) -> None:
        self._bridge = entry.runtime_data.bridge
        self._attr_translation_key = key
        # The controller's serial (or host) survives removing and re-adding the entry.
        device_id = controller_id(entry)
        info = entry.runtime_data.info
        self._attr_unique_id = f"{device_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            manufacturer="Nanoleaf",
            model=entry.data.get(CONF_MODEL),
            name=entry.title,
            serial_number=info.serial,
            sw_version=info.firmware,
            hw_version=info.hardware,
        )

    async def async_added_to_hass(self) -> None:
        """Follow the bridge's pushes."""
        await super().async_added_to_hass()
        self.async_on_remove(self._bridge.status.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        """False while the controller is unreachable."""
        return self._bridge.status.available
