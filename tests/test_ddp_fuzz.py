"""Seeded fuzz of the DDP parser and assembler."""

import random

import pytest

from custom_components.leafstream.ddp import DdpAssembler

LED_COUNT = 50
GOLDEN = [
    bytes.fromhex("41 01 0B 01 00 00 00 00 00 09 FF 00 00 00 FF 00 00 00 FF"),
    bytes.fromhex("51 00 0B 01 00 00 00 00 00 03 00 00 00 01 01 02 03"),
    bytes.fromhex("40 01 0B 01 00 00 00 00 05 A0") + b"\x11" * 1440,
    bytes.fromhex("41 02 0B 01 00 00 05 A0 00 1E") + b"\x22" * 30,
]


def mutate(rng: random.Random, data: bytes) -> bytes:
    """Flip a byte, truncate, or extend with random bytes."""
    kind = rng.randrange(3)
    if kind == 0:
        raw = bytearray(data)
        raw[rng.randrange(len(raw))] = rng.randrange(256)
        return bytes(raw)
    if kind == 1:
        return data[: rng.randrange(len(data) + 1)]
    return data + rng.randbytes(rng.randrange(1, 64))


@pytest.mark.parametrize("first_led", [0, 7])
def test_fuzz_never_raises_and_keeps_invariants(first_led: int) -> None:
    """Random and mutated datagrams never break the buffer or the accounting."""
    rng = random.Random(0)
    datagrams = [rng.randbytes(rng.randrange(1501)) for _ in range(5000)]
    datagrams += [mutate(rng, g) for g in GOLDEN for _ in range(500)]
    assembler = DdpAssembler(LED_COUNT, first_led=first_led)
    for data in datagrams:
        frame = assembler.feed(data)
        assert frame is None or len(frame) == LED_COUNT * 3
        assert len(assembler._buffer) == (first_led + LED_COUNT) * 3
    assert sum(assembler.drops.values()) + assembler.accepted == len(datagrams)
    golden = bytes.fromhex("FF0000 00FF00 0000FF") + bytes((first_led + LED_COUNT) * 3 - 9)
    assert assembler.feed(GOLDEN[0]) == golden[first_led * 3 :]
