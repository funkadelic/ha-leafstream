"""Builds Nanoleaf extControl v2 datagrams from a flat RGB frame."""

import struct
from collections.abc import Sequence
from typing import Final

RECORD: Final = struct.Struct(">HBBBBH")
COUNT: Final = struct.Struct(">H")
MAX_LEDS_PER_DATAGRAM: Final = 150


def build_datagrams(
    ids: Sequence[int],
    rgb: bytes,
    *,
    transition: int = 0,
    max_leds_per_datagram: int = MAX_LEDS_PER_DATAGRAM,
) -> list[bytes]:
    """Pack RGB bytes (3 per id) into datagrams of at most max_leds_per_datagram LEDs."""
    datagrams: list[bytes] = []
    for start in range(0, len(ids), max_leds_per_datagram):
        chunk = ids[start : start + max_leds_per_datagram]
        parts = [COUNT.pack(len(chunk))]
        for i, light in enumerate(chunk, start):
            r, g, b = rgb[3 * i : 3 * i + 3]
            parts.append(RECORD.pack(light, r, g, b, 0, transition))
        datagrams.append(b"".join(parts))
    return datagrams
