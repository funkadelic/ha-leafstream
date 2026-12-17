"""Judge the LED count WLED sends against this entry's range, and log a difference once."""

import logging
from collections.abc import Callable
from typing import Final

_LOGGER = logging.getLogger(__name__)

_COUNT_MISMATCH: Final = (
    "WLED sends %d LEDs but the controller has %d: the difference is %s. "
    "If the controller's count is right, set WLED's LED count to %d"
)
_RANGE_MISMATCH: Final = (
    "WLED sends %d LEDs but this controller's range needs %d: the difference is %s. "
    "If the controller's count is right, set WLED's LED count to %d"
)


class CountMismatch:
    """Compares each push's WLED LED count with the end of this entry's range."""

    def __init__(self, offset: int, count: int, sole: Callable[[], bool]) -> None:
        self._offset = offset
        self._end = offset + count
        self._sole = sole
        self._warned_for: tuple[int, bool] | None = None

    def check(self, wled_leds: int) -> bool:
        """Log a differing count once; True when it differs, which warrants a re-read of the controller's count."""
        if wled_leds == self._end:
            return False
        quiet = wled_leds > self._end and not self._sole()
        if (wled_leds, quiet) != self._warned_for:
            self._warned_for = (wled_leds, quiet)  # keyed on quiet too, so losing a sibling still warns
            if quiet:
                _LOGGER.debug(
                    "WLED sends %d LEDs and this controller's range needs %d: the rest is for the other controllers",
                    wled_leds,
                    self._end,
                )
            else:
                fate = "clipped" if wled_leds > self._end else "padded with black"
                _LOGGER.warning(_RANGE_MISMATCH if self._offset else _COUNT_MISMATCH, wled_leds, self._end, fate, self._end)
        return True  # a longer frame beside other entries too: this controller may have grown
