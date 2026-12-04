"""DDP (Distributed Display Protocol) datagram parsing and frame assembly."""

import struct
from dataclasses import dataclass
from typing import Final

HEADER: Final = struct.Struct(">BBBBIH")
FLAG_PUSH: Final = 0x01


@dataclass(frozen=True, slots=True)
class DdpPacket:
    """One parsed DDP packet."""

    push: bool
    offset: int
    payload: bytes


def parse(data: bytes) -> DdpPacket:
    """Parse a well-formed DDP datagram."""
    flags, _seq, _dtype, _dest, offset, length = HEADER.unpack_from(data)
    start = HEADER.size
    return DdpPacket(bool(flags & FLAG_PUSH), offset, data[start : start + length])


class DdpAssembler:
    """Writes packet payloads into one fixed RGB buffer and emits it on push."""

    def __init__(self, led_count: int) -> None:
        """Allocate a buffer of led_count * 3 bytes."""
        self._buffer = bytearray(led_count * 3)

    def feed(self, data: bytes) -> bytes | None:
        """Apply one datagram; return a frame snapshot when it carries push."""
        packet = parse(data)
        self._buffer[packet.offset : packet.offset + len(packet.payload)] = packet.payload
        return bytes(self._buffer) if packet.push else None
