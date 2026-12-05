"""Maps WLED LED positions to Nanoleaf light indexes."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal, Protocol

MAPPER_INDEX: Final = "index"
TESTED_MODELS: Final = frozenset({"NL73K3"})
ESSENTIALS_MODELS: Final = frozenset({"NL71K1", "NL71K2", "NL72K1", "NL72K3", "NL72K4", "NL72K6", "NL73K1", "NL75K1"})
PANEL_MODELS: Final = frozenset({"NL22", "NL29", "NL42", "NL45", "NL47", "NL48", "NL52", "NL55", "NL59", "NL69"})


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


class UnsupportedDevice(Exception):
    """The controller cannot be driven; reason is unsupported_model or no_leds."""

    def __init__(self, reason: str, model: str) -> None:
        super().__init__(f"{reason}: {model}")
        self.reason = reason
        self.model = model


type Status = Literal["tested", "untested", "unknown"]


@dataclass(frozen=True)
class Selection:
    """A mapper plus how well the controller model is known."""

    mapper: Mapper
    status: Status


def select_mapper(model: str, led_count: int, *, has_panel_layout: bool) -> Selection:
    """Pick the mapper for a controller, or raise UnsupportedDevice."""
    model = model.strip()
    if has_panel_layout or model in PANEL_MODELS:
        raise UnsupportedDevice("unsupported_model", model)
    if led_count < 1:
        raise UnsupportedDevice("no_leds", model)
    status: Status = "unknown"
    if model in TESTED_MODELS:
        status = "tested"
    elif model in ESSENTIALS_MODELS:
        status = "untested"
    return Selection(IndexMapper(led_count), status)
