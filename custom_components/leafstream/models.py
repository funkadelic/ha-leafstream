"""Model gate: which Nanoleaf controllers leafstream drives."""

from typing import Final, Literal

TESTED_MODELS: Final = frozenset({"NL73K3"})
ESSENTIALS_MODELS: Final = frozenset({"NL71K1", "NL71K2", "NL72K1", "NL72K3", "NL72K4", "NL72K6", "NL73K1", "NL75K1"})
PANEL_MODELS: Final = frozenset({"NL22", "NL29", "NL42", "NL45", "NL47", "NL48", "NL52", "NL55", "NL59", "NL69"})


class UnsupportedDevice(Exception):
    """The controller cannot be driven; reason is unsupported_model or no_leds."""

    def __init__(self, reason: str, model: str) -> None:
        super().__init__(f"{reason}: {model}")
        self.reason = reason
        self.model = model


type Status = Literal["tested", "untested", "unknown"]


def model_status(model: str, led_count: int, *, has_panel_layout: bool) -> Status:
    """Return how well the controller model is known, or raise UnsupportedDevice."""
    model = model.strip()
    if has_panel_layout or model in PANEL_MODELS:
        raise UnsupportedDevice("unsupported_model", model)
    if led_count < 1:
        raise UnsupportedDevice("no_leds", model)
    if model in TESTED_MODELS:
        return "tested"
    if model in ESSENTIALS_MODELS:
        return "untested"
    return "unknown"
