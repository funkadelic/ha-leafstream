"""Maps WLED LED positions to Nanoleaf light indexes."""

from collections.abc import Sequence
from typing import Final, Protocol

MAPPER_INDEX: Final = "index"


class Mapper(Protocol):
    """Translates WLED LED positions into Nanoleaf indexes."""

    @property
    def led_count(self) -> int:
        """Number of LEDs the mapper covers."""

    def ids(self) -> Sequence[int]:
        """Return the Nanoleaf index for each WLED LED, in LED order."""


class IndexMapper:
    """WLED LED n drives Nanoleaf index n."""

    def __init__(self, led_count: int) -> None:
        self._led_count = led_count
        self._ids = range(led_count)

    @property
    def led_count(self) -> int:
        """Number of LEDs the mapper covers."""
        return self._led_count

    def ids(self) -> Sequence[int]:
        """Return the Nanoleaf index for each WLED LED, in LED order."""
        return self._ids
