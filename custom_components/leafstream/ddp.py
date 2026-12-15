"""DDP (Distributed Display Protocol) datagram parsing and frame assembly."""

import logging
import struct
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

_LOGGER = logging.getLogger(__name__)

HEADER: Final = struct.Struct(">BBBBIH")
VERSION_MASK: Final = 0xC0
VERSION_1: Final = 0x40
FLAG_PUSH: Final = 0x01
FLAG_QUERY: Final = 0x02
FLAG_REPLY: Final = 0x04
FLAG_STORAGE: Final = 0x08
FLAG_TIMECODE: Final = 0x10
TIMECODE_LEN: Final = 4
MAX_DATA_LEN: Final = 1440
DISPLAY_IDS: Final = frozenset({1, 255})
RGB_TYPES: Final = frozenset({0x0B, 0x01, 0x00})


class DropReason(StrEnum):
    """Why a datagram was not applied to the frame."""

    SHORT = "short"
    VERSION = "version"
    QUERY_REPLY = "query_reply"
    STORAGE = "storage"
    DEST_ID = "dest_id"
    DATA_TYPE = "data_type"
    OVERSIZED = "oversized"
    TRUNCATED = "truncated"
    OUT_OF_RANGE = "out_of_range"


# Legitimate DDP traffic the bridge ignores; out-of-range packets also trigger the one-time LED-count warning.
BENIGN_DROPS: Final = frozenset({DropReason.QUERY_REPLY, DropReason.STORAGE, DropReason.OUT_OF_RANGE})


@dataclass(frozen=True, slots=True)
class DdpPacket:
    """One parsed DDP packet."""

    push: bool
    offset: int
    payload: bytes


def parse(data: bytes) -> DdpPacket | DropReason:
    """Parse a datagram, returning the drop reason for anything unusable."""
    if len(data) < HEADER.size:
        return DropReason.SHORT
    flags, _seq, data_type, dest, offset, length = HEADER.unpack_from(data)
    start = HEADER.size + (TIMECODE_LEN if flags & FLAG_TIMECODE else 0)
    if len(data) < start:
        return DropReason.SHORT
    if flags & VERSION_MASK != VERSION_1:
        return DropReason.VERSION
    if flags & (FLAG_QUERY | FLAG_REPLY):
        return DropReason.QUERY_REPLY
    if flags & FLAG_STORAGE:
        return DropReason.STORAGE
    if dest not in DISPLAY_IDS:
        return DropReason.DEST_ID
    if data_type not in RGB_TYPES:
        return DropReason.DATA_TYPE
    if length > MAX_DATA_LEN:
        return DropReason.OVERSIZED
    if len(data) < start + length:
        return DropReason.TRUNCATED
    return DdpPacket(bool(flags & FLAG_PUSH), offset, data[start : start + length])


_COUNT_MISMATCH: Final = (
    "WLED sends %d LEDs but the controller has %d: the difference is %s. "
    "If the controller's count is right, set WLED's LED count to %d"
)
_RANGE_MISMATCH: Final = (
    "WLED sends %d LEDs but this controller's range needs %d: the difference is %s. "
    "If the controller's count is right, set WLED's LED count to %d"
)


class DdpAssembler:
    """Writes packet payloads into one fixed RGB buffer and emits it on push."""

    def __init__(
        self,
        led_count: int,
        on_mismatch: Callable[[], None] = lambda: None,
        *,
        first_led: int = 0,
        sole: Callable[[], bool] = lambda: True,
        on_length: Callable[[int], None] = lambda _leds: None,
    ) -> None:
        """Hold (first_led + led_count) * 3 bytes, emit the led_count LEDs from first_led; sole() is true for a lone entry."""
        self._sole = sole
        self._on_length = on_length
        self._on_mismatch = on_mismatch
        self._buffer = bytearray((first_led + led_count) * 3)
        self._start = first_led * 3
        self._end_led = first_led + led_count
        self._extent = 0
        self._warned_for: tuple[int, bool] | None = None
        self.led_count = led_count
        self.accepted = 0
        self.drops: Counter[DropReason] = Counter()

    def feed(self, data: bytes) -> bytes | None:
        """Apply one datagram; return a frame snapshot when it carries push."""
        packet = parse(data)
        if isinstance(packet, DropReason):
            self.drops[packet] += 1
            return None
        size = len(self._buffer)
        payload = packet.payload
        if payload:
            self._extent = max(self._extent, packet.offset + len(payload))
        if payload and packet.offset >= size:
            self.drops[DropReason.OUT_OF_RANGE] += 1
        else:
            chunk = payload[: size - packet.offset]
            self._buffer[packet.offset : packet.offset + len(chunk)] = chunk
            self.accepted += 1
        if not packet.push:
            return None
        if 0 < self._extent < size:
            self._buffer[self._extent :] = bytes(size - self._extent)  # shorter frame: pad with black
        self._check_led_count()
        return bytes(self._buffer[self._start :])

    def _check_led_count(self) -> None:
        """Report every push's WLED LED count; warn once for each count that differs from the controller's."""
        wled_leds, self._extent = self._extent // 3, 0
        if not wled_leds:
            return
        self._on_length(wled_leds)
        if wled_leds == self._end_led:
            return
        self._on_mismatch()
        quiet = wled_leds > self._end_led and not self._sole()
        if (wled_leds, quiet) == self._warned_for:
            return
        self._warned_for = (wled_leds, quiet)  # keyed on quiet too, so losing a sibling still warns
        if quiet:
            _LOGGER.debug(
                "WLED sends %d LEDs and this controller's range needs %d: the rest is for the other controllers",
                wled_leds,
                self._end_led,
            )
            return
        fate = "clipped" if wled_leds > self._end_led else "padded with black"
        _LOGGER.warning(
            _RANGE_MISMATCH if self._start else _COUNT_MISMATCH,
            wled_leds,
            self._end_led,
            fate,
            self._end_led,
        )
