"""Constants for the Leafstream integration."""

from typing import Final

DOMAIN: Final = "leafstream"

CONF_MAX_FPS: Final = "max_fps"
CONF_LED_COUNT: Final = "led_count"
CONF_MODEL: Final = "model"
CONF_MAPPER: Final = "mapper"
CONF_TRANSITION: Final = "transition"

DEFAULT_PORT: Final = 4048
DEFAULT_MAX_FPS: Final = 45
MAX_FPS_MIN: Final = 1
MAX_FPS_MAX: Final = 60
KEYFRAME_INTERVAL: Final = 1.0
DEFAULT_TRANSITION: Final = 0  # in 100 ms units
