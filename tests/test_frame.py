"""Frame builder tests."""

from collections.abc import Sequence

import pytest

from custom_components.leafstream.frame import MAX_LEDS_PER_DATAGRAM, build_datagrams, gamma_lut
from custom_components.leafstream.mapping import IndexMapper

RGB = bytes.fromhex("FF0000 00FF00 0000FF")


class ReversedMapper:
    """Test-only mapper that numbers the lights back to front."""

    led_count = 3

    def ids(self) -> Sequence[int]:
        return [2, 1, 0]


def test_golden_frame_to_datagram() -> None:
    expected = bytes.fromhex(
        "00 03 | 00 00 FF 00 00 00 00 00 | 00 01 00 FF 00 00 00 00 | 00 02 00 00 FF 00 00 00".replace("|", "")
    )
    mapper = IndexMapper(3)
    assert mapper.led_count == 3
    assert build_datagrams(mapper.ids(), RGB) == [expected]


def test_reversed_mapper_changes_only_indexes() -> None:
    expected = bytes.fromhex(
        "00 03 | 00 02 FF 00 00 00 00 00 | 00 01 00 FF 00 00 00 00 | 00 00 00 00 FF 00 00 00".replace("|", "")
    )
    assert build_datagrams(ReversedMapper().ids(), RGB) == [expected]


def sizes(datagrams: list[bytes]) -> list[int]:
    return [int.from_bytes(d[:2]) for d in datagrams]


def rgb_for(n: int) -> bytes:
    return bytes(i % 256 for i in range(3 * n))


def test_two_led_golden() -> None:
    expected = bytes.fromhex("0002 0000FF0000000000 000100FF00000000")
    assert build_datagrams([0, 1], bytes.fromhex("FF0000 00FF00")) == [expected]
    assert len(expected) == 18


def test_183_leds_fit_one_1466_byte_datagram() -> None:
    out = build_datagrams(range(183), rgb_for(183), max_leds_per_datagram=183)
    assert [len(d) for d in out] == [1466]


def test_184_leds_split_183_and_1() -> None:
    out = build_datagrams(range(184), rgb_for(184), max_leds_per_datagram=183)
    assert sizes(out) == [183, 1]


def test_two_full_datagrams_at_default() -> None:
    assert MAX_LEDS_PER_DATAGRAM == 150  # carried over unmeasured; a change needs a new measurement
    n = 2 * MAX_LEDS_PER_DATAGRAM
    out = build_datagrams(range(n), rgb_for(n))
    assert sizes(out) == [MAX_LEDS_PER_DATAGRAM] * 2
    assert [len(d) for d in out] == [2 + 8 * MAX_LEDS_PER_DATAGRAM] * 2


def test_one_over_the_default_splits_off_one_led() -> None:
    n = MAX_LEDS_PER_DATAGRAM + 1
    assert sizes(build_datagrams(range(n), rgb_for(n))) == [MAX_LEDS_PER_DATAGRAM, 1]


def test_small_chunk_splits_evenly_then_remainder() -> None:
    assert sizes(build_datagrams(range(50), rgb_for(50), max_leds_per_datagram=20)) == [20, 20, 10]


def test_one_led_per_datagram_is_allowed() -> None:
    assert sizes(build_datagrams(range(3), rgb_for(3), max_leds_per_datagram=1)) == [1, 1, 1]


def test_chunk_keeps_global_indexes_and_colours() -> None:
    out = build_datagrams([5, 6, 7], bytes.fromhex("010203 040506 070809"), max_leds_per_datagram=2)
    assert out[1] == bytes.fromhex("0001 0007 070809 00 0000")


def test_transition_packs_in_every_record() -> None:
    out = build_datagrams([0, 1], bytes(6), transition=7)
    assert out[0][2:10] == bytes.fromhex("0000 000000 00 0007")
    assert out[0][10:18] == bytes.fromhex("0001 000000 00 0007")


def test_extreme_index_and_colour_values_pass_through() -> None:
    out = build_datagrams([65535], bytes([0, 255, 128]))
    assert out == [bytes.fromhex("0001 FFFF 00FF80 00 0000")]


@pytest.mark.parametrize("limit", [0, -1])
def test_rejects_chunk_limit_below_one(limit: int) -> None:
    with pytest.raises(ValueError, match=r"^max_leds_per_datagram must be at least 1$"):
        build_datagrams([0], bytes(3), max_leds_per_datagram=limit)


@pytest.mark.parametrize("rgb", [bytes(2), bytes(4)])
def test_rejects_rgb_length_mismatch(rgb: bytes) -> None:
    with pytest.raises(ValueError, match=r"^rgb must hold 3 bytes per id$"):
        build_datagrams([0], rgb)


def test_empty_ids_return_no_datagrams() -> None:
    assert build_datagrams([], b"") == []


def test_gamma_lut_is_off_at_one_and_a_monotonic_curve_otherwise() -> None:
    """Gamma 1.0 builds no table; 2.2 keeps the ends, darkens the middle and never decreases."""
    assert gamma_lut(1.0) is None
    lut = gamma_lut(2.2)
    assert lut is not None
    assert len(lut) == 256
    assert (lut[0], lut[128], lut[255]) == (0, 56, 255)
    assert list(lut) == sorted(lut)


def test_gamma_above_one_always_builds_a_table() -> None:
    """Even a mild or 2.0 gamma darkens the midpoint instead of being treated as off."""
    for gamma, mid in ((1.5, 91), (2.0, 64)):
        lut = gamma_lut(gamma)
        assert lut is not None
        assert lut[128] == mid
