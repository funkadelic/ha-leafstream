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

    def __init__(self, entry: LeafstreamConfigEntry, key: str) -> None:
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            manufacturer="Nanoleaf",
            model=entry.data.get(CONF_MODEL),
            name=entry.title,
        )
