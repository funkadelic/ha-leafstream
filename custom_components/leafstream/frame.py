"""Builds Nanoleaf extControl v2 datagrams from a flat RGB frame."""

import struct
from collections.abc import Sequence
from typing import Final

RECORD: Final = struct.Struct(">HBBBBH")
COUNT: Final = struct.Struct(">H")
# Carried over, not measured: the probe string has only 10 pucks, too few to test a split.
MAX_LEDS_PER_DATAGRAM: Final = 150


def build_datagrams(
    ids: Sequence[int],
    rgb: bytes,
    *,
    transition: int = 0,
    max_leds_per_datagram: int = MAX_LEDS_PER_DATAGRAM,
) -> list[bytes]:
    """Pack RGB bytes (3 per id) into datagrams of at most max_leds_per_datagram LEDs."""
    if max_leds_per_datagram < 1:
        raise ValueError("max_leds_per_datagram must be at least 1")
    if len(rgb) != 3 * len(ids):
        raise ValueError("rgb must hold 3 bytes per id")
    datagrams: list[bytes] = []
    for start in range(0, len(ids), max_leds_per_datagram):
        chunk = ids[start : start + max_leds_per_datagram]
        parts = [COUNT.pack(len(chunk))]
        for i, light in enumerate(chunk, start):
            r, g, b = rgb[3 * i : 3 * i + 3]
            parts.append(RECORD.pack(light, r, g, b, 0, transition))
        datagrams.append(b"".join(parts))
    return datagrams


def gamma_lut(gamma: float) -> bytes | None:
    """A 256-entry channel table for the gamma, or None at 1.0 (off)."""
    if gamma <= 1.0:  # the reader clamps to 1.0..3.0, so this means off
        return None
    return bytes(round(255 * (i / 255) ** gamma) for i in range(256))
