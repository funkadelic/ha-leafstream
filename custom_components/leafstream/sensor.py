"""Diagnostic sensors that refresh from one shared 1 s tick."""

from abc import abstractmethod
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval

from .entity import LeafstreamEntity

if TYPE_CHECKING:
    from . import LeafstreamConfigEntry

PARALLEL_UPDATES = 0  # push entities: nothing is fetched, so nothing needs serializing


class _Tick:
    """One 1 s interval shared by the sensors; it runs only while a sensor is added."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._sensors: set[_TickSensor] = set()
        self._cancel: CALLBACK_TYPE | None = None

    def add(self, sensor: _TickSensor) -> Callable[[], None]:
        """Subscribe a sensor; returns its remover."""
        if not self._sensors:
            self._cancel = async_track_time_interval(self._hass, self._fire, timedelta(seconds=1), name="leafstream sensors")
        self._sensors.add(sensor)
        return partial(self._remove, sensor)

    def _remove(self, sensor: _TickSensor) -> None:
        self._sensors.discard(sensor)
        if not self._sensors and self._cancel is not None:
            self._cancel()
            self._cancel = None

    @callback
    def _fire(self, _now: object) -> None:
        for sensor in tuple(self._sensors):
            sensor.refresh()


async def async_setup_entry(
    hass: HomeAssistant, entry: LeafstreamConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the diagnostic sensors."""
    tick = _Tick(hass)
    async_add_entities([FramesPerSecondSensor(entry, tick), LastFrameSensor(entry, tick), ErrorCountSensor(entry, tick)])


class _TickSensor(LeafstreamEntity, SensorEntity):
    """A diagnostic sensor that writes state only when its value changed."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: LeafstreamConfigEntry, key: str, tick: _Tick) -> None:
        super().__init__(entry, key)
        self._tick = tick

    async def async_added_to_hass(self) -> None:
        """Join the shared tick."""
        await super().async_added_to_hass()
        self.async_on_remove(self._tick.add(self))

    @abstractmethod
    def read(self) -> int | datetime | None:
        """The current value."""

    def refresh(self) -> None:
        """Write state if the value changed."""
        if (value := self.read()) != self._attr_native_value:
            self._attr_native_value = value
            self.async_write_ha_state()


class FramesPerSecondSensor(_TickSensor):
    """Frames sent to the controller since the previous tick."""

    _attr_native_unit_of_measurement = "fps"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_value = 0

    def __init__(self, entry: LeafstreamConfigEntry, tick: _Tick) -> None:
        super().__init__(entry, "frames_per_second", tick)
        self._seen = 0

    def read(self) -> int:
        """Frames sent since the last read."""
        sent = self._bridge.frames_sent
        sent, self._seen = sent - self._seen, sent
        return sent


class LastFrameSensor(_TickSensor):
    """When a frame last went out to the controller."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, entry: LeafstreamConfigEntry, tick: _Tick) -> None:
        super().__init__(entry, "last_frame", tick)

    def read(self) -> datetime | None:
        """The last send, or None before the first."""
        return self._bridge.last_frame_at


class ErrorCountSensor(_TickSensor):
    """Faults since load: bad DDP packets, UDP errors and failed display PUTs."""

    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_value = 0

    def __init__(self, entry: LeafstreamConfigEntry, tick: _Tick) -> None:
        super().__init__(entry, "error_count", tick)

    def read(self) -> int:
        """All fault counts added up."""
        return sum(self._bridge.error_counts().values())
