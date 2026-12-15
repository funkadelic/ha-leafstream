"""Constants for the Leafstream integration."""

from typing import Final

DOMAIN: Final = "leafstream"

CONF_MAX_FPS: Final = "max_fps"
CONF_LED_COUNT: Final = "led_count"
CONF_LED_OFFSET: Final = "led_offset"
CONF_MODEL: Final = "model"
CONF_TRANSITION: Final = "transition"
CONF_SOURCE_IP: Final = "source_ip"
CONF_GAMMA: Final = "gamma"  # only the key older versions stored
CONF_HOST_KEYED: Final = "host_keyed"  # unique id is the first host, not a serial

DEFAULT_PORT: Final = 4048
DEFAULT_MAX_FPS: Final = 45
MAX_FPS_MIN: Final = 1
MAX_FPS_MAX: Final = 60
KEYFRAME_INTERVAL: Final = 1.0
DEFAULT_TRANSITION: Final = 0  # in 100 ms units
TRANSITION_MAX: Final = 20  # in 100 ms units, so 2 s
LED_OFFSET_MAX: Final = 16384  # far past any real string; caps the frame buffer a typed offset can size
NO_FRAMES_TIMEOUT: Final = 900.0  # 15 minutes without a WLED frame raises the Repairs issue
SHORT_FRAMES_TIMEOUT: Final = 60.0  # frames short of an entry's range this long raise the Repairs issue
