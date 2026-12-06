"""Shared base for leafstream entities."""

from typing import TYPE_CHECKING

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import CONF_MODEL, DOMAIN

if TYPE_CHECKING:
    from . import LeafstreamConfigEntry


class LeafstreamEntity(Entity):
    """An entity on the controller's device."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: LeafstreamConfigEntry, key: str) -> None:
        self._bridge = entry.runtime_data.bridge
        self._attr_translation_key = key
        # The controller's serial (or host) survives removing and re-adding the entry.
        controller_id = entry.unique_id or entry.entry_id
        self._attr_unique_id = f"{controller_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, controller_id)},
            manufacturer="Nanoleaf",
            model=entry.data.get(CONF_MODEL),
            name=entry.title,
        )

    async def async_added_to_hass(self) -> None:
        """Follow the bridge's pushes."""
        await super().async_added_to_hass()
        self.async_on_remove(self._bridge.status.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        """False while the controller is unreachable."""
        return self._bridge.status.available
