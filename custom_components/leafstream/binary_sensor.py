"""The Streaming and WLED binary sensors."""

from typing import TYPE_CHECKING

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import LeafstreamEntity

if TYPE_CHECKING:
    from . import LeafstreamConfigEntry

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: LeafstreamConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the Streaming and WLED sensors."""
    async_add_entities([StreamingSensor(entry), WledSensor(entry)])


class StreamingSensor(LeafstreamEntity, BinarySensorEntity):
    """On while frames are being sent to the lights."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, entry: LeafstreamConfigEntry) -> None:
        super().__init__(entry, "streaming")

    @property
    def is_on(self) -> bool:
        """Whether the bridge is sending."""
        return self._bridge.streaming


class WledSensor(LeafstreamEntity, BinarySensorEntity):
    """Connected while WLED frames arrive, even while paused or handed off."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: LeafstreamConfigEntry) -> None:
        super().__init__(entry, "wled")

    @property
    def available(self) -> bool:
        """Always: frames arrive whether or not the controller answers."""
        return True

    @property
    def is_on(self) -> bool:
        """Whether WLED has sent a frame within the idle window."""
        return self._bridge.receiving
