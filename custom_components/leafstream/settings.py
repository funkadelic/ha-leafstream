"""The one reader of the tuning keys, with defaults and clamps."""

import math
from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    CONF_LED_OFFSET,
    CONF_MAX_FPS,
    CONF_SOURCE_IP,
    CONF_TRANSITION,
    DEFAULT_MAX_FPS,
    DEFAULT_TRANSITION,
    DOMAIN,
    LED_OFFSET_MAX,
    MAX_FPS_MAX,
    MAX_FPS_MIN,
    TRANSITION_MAX,
)


def _whole(value: float) -> int:
    """The value truncated to an int; inf and nan, which a box selector lets through, read as 0."""
    return int(value) if math.isfinite(value) else 0


def clamp_max_fps(value: float) -> int:
    """Max FPS limited to the supported range."""
    return min(max(_whole(value), MAX_FPS_MIN), MAX_FPS_MAX)


def clamp_transition(value: float) -> int:
    """Transition limited to 0..TRANSITION_MAX, so it never overflows the wire field."""
    return min(max(_whole(value), 0), TRANSITION_MAX)


def clamp_led_offset(value: float) -> int:
    """LED offset limited to 0..LED_OFFSET_MAX, clamped and never refused."""
    return min(max(_whole(value), 0), LED_OFFSET_MAX)


def sole_entry(hass: HomeAssistant) -> Callable[[], bool]:
    """A live check that this is the only Leafstream entry, disabled ones included."""
    return lambda: len(hass.config_entries.async_entries(DOMAIN)) == 1


@dataclass(frozen=True, slots=True)
class Settings:
    """Tuning for one entry: entry options win over entry data, then defaults."""

    max_fps: int
    source_ip: str | None
    transition: int
    led_offset: int

    @classmethod
    def from_entry(cls, entry: ConfigEntry) -> Settings:
        """Read the merged data and options of an entry."""
        merged = {**entry.data, **entry.options}
        return cls(
            max_fps=clamp_max_fps(merged.get(CONF_MAX_FPS, DEFAULT_MAX_FPS)),
            source_ip=merged.get(CONF_SOURCE_IP) or None,
            transition=clamp_transition(merged.get(CONF_TRANSITION, DEFAULT_TRANSITION)),
            led_offset=clamp_led_offset(merged.get(CONF_LED_OFFSET, 0)),
        )
