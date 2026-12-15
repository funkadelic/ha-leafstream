"""Diagnostic sensors that refresh every second."""

from abc import abstractmethod
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval

from .entity import LeafstreamEntity
from .settings import Settings

if TYPE_CHECKING:
    from . import LeafstreamConfigEntry

PARALLEL_UPDATES = 0  # push entities: nothing is fetched, so nothing needs serializing


async def async_setup_entry(
    hass: HomeAssistant, entry: LeafstreamConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the diagnostic sensors."""
    async_add_entities([FramesPerSecondSensor(entry), ErrorCountSensor(entry), LedCountSensor(entry), LedOffsetSensor(entry)])


class _TickSensor(LeafstreamEntity, SensorEntity):
    """A diagnostic sensor that writes state only when its value changed."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    async def async_added_to_hass(self) -> None:
        """Refresh every second while added."""
        await super().async_added_to_hass()
        self.async_on_remove(async_track_time_interval(self.hass, self._fire, timedelta(seconds=1), name="leafstream sensor"))

    def time(self) -> float:
        """The loop's monotonic clock; a wall-clock step cannot skew a gap measured with it."""
        return self.hass.loop.time()

    @callback
    def _fire(self, _now: datetime) -> None:
        self.refresh()

    @abstractmethod
    def read(self) -> float:
        """The current value."""

    def refresh(self) -> None:
        """Write state if the value changed."""
        if (value := self.read()) != self._attr_native_value:
            self._attr_native_value = value
            self.async_write_ha_state()


class FramesPerSecondSensor(_TickSensor):
    """Frames sent to the controller since the previous tick."""

    _attr_entity_registry_enabled_default = False  # off on new installs: it writes state every second while streaming
    _attr_native_unit_of_measurement = "fps"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_value = 0.0

    def __init__(self, entry: LeafstreamConfigEntry) -> None:
        super().__init__(entry, "frames_per_second")
        self._seen = 0
        self._seen_at = 0.0

    async def async_added_to_hass(self) -> None:
        """Count from here: frames sent before the sensor joined are not its."""
        await super().async_added_to_hass()
        self._seen, self._seen_at = self._bridge.frames_sent, self.time()

    def read(self) -> float:
        """Frames per second over the real gap since the last read, to one decimal; a late tick does not inflate it."""
        sent, now = self._bridge.frames_sent, self.time()
        frames, elapsed, self._seen, self._seen_at = sent - self._seen, now - self._seen_at, sent, now
        return round(frames / elapsed, 1)


class _LocalSensor(_TickSensor):
    """A sensor of the bridge's own record, which stays readable while the controller is down."""

    @property
    def available(self) -> bool:
        """Always: its value does not come from the controller."""
        return True


class ErrorCountSensor(_LocalSensor):
    """Faults since load: bad DDP packets, UDP errors and failed display PUTs."""

    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_value = 0

    def __init__(self, entry: LeafstreamConfigEntry) -> None:
        super().__init__(entry, "error_count")
        self._high = 0

    def read(self) -> int:
        """All fault counts added up; never lower than before, as a stop zeroes the closed sockets' counts."""
        self._high = max(self._high, sum(self._bridge.error_counts().values()))
        return self._high


class _FixedSensor(LeafstreamEntity, SensorEntity):
    """A diagnostic value fixed for the loaded entry; a change reloads the entry."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self) -> bool:
        """Always: the value is the bridge's own record."""
        return True


class LedCountSensor(_FixedSensor):
    """The LED count read from the controller at setup."""

    def __init__(self, entry: LeafstreamConfigEntry) -> None:
        super().__init__(entry, "led_count")
        self._attr_native_value = entry.runtime_data.led_count


class LedOffsetSensor(_FixedSensor):
    """The first LED of the WLED frame this entry plays."""

    def __init__(self, entry: LeafstreamConfigEntry) -> None:
        super().__init__(entry, "led_offset")
        self._attr_native_value = Settings.from_entry(entry).led_offset
