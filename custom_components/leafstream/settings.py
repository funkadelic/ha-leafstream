"""The one reader of the tuning keys, with defaults and clamps."""

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry

from . import const
from .const import (
    CONF_GAMMA,
    CONF_MAX_FPS,
    CONF_SOURCE_IP,
    CONF_TRANSITION,
    DEFAULT_GAMMA,
    DEFAULT_MAX_FPS,
    DEFAULT_TRANSITION,
    GAMMA_MAX,
    GAMMA_MIN,
    MAX_FPS_MAX,
    MAX_FPS_MIN,
    TRANSITION_MAX,
)


def clamp_max_fps(value: float) -> int:
    """Max FPS limited to the supported range."""
    return min(max(int(value), MAX_FPS_MIN), MAX_FPS_MAX)


def clamp_transition(value: float) -> int:
    """Transition limited to 0..TRANSITION_MAX, so it never overflows the wire field."""
    return min(max(int(value), 0), TRANSITION_MAX)


@dataclass(frozen=True, slots=True)
class Settings:
    """Tuning for one entry: entry options win over entry data, then defaults."""

    port: int
    max_fps: int
    source_ip: str | None
    gamma: float
    transition: int

    @classmethod
    def from_entry(cls, entry: ConfigEntry) -> Settings:
        """Read the merged data and options of an entry."""
        merged = {**entry.data, **entry.options}
        gamma = min(max(float(merged.get(CONF_GAMMA, DEFAULT_GAMMA)), GAMMA_MIN), GAMMA_MAX)
        return cls(
            port=const.DEFAULT_PORT,  # WLED always sends DDP to 4048, so a port stored by an older version is ignored
            max_fps=clamp_max_fps(merged.get(CONF_MAX_FPS, DEFAULT_MAX_FPS)),
            source_ip=merged.get(CONF_SOURCE_IP) or None,
            gamma=round(gamma, 1),
            transition=clamp_transition(merged.get(CONF_TRANSITION, DEFAULT_TRANSITION)),
        )
