"""The Streaming binary sensor."""

from typing import TYPE_CHECKING

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import LeafstreamEntity

if TYPE_CHECKING:
    from . import LeafstreamConfigEntry

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: LeafstreamConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the Streaming sensor."""
    async_add_entities([StreamingSensor(entry)])


class StreamingSensor(LeafstreamEntity, BinarySensorEntity):
    """On while frames are being sent to the lights."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, entry: LeafstreamConfigEntry) -> None:
        super().__init__(entry, "streaming")

    @property
    def is_on(self) -> bool:
        """Whether the bridge is sending."""
        return self._bridge.streaming
