"""Delta encoder tests."""

import pytest

from custom_components.leafstream.delta import DeltaEncoder

RGB = bytes.fromhex("FF0000 00FF00 0000FF")


class Clock:
    """A settable clock."""

    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def clock() -> Clock:
    return Clock()


def encoder(clock: Clock, ids: list[int] | None = None) -> DeltaEncoder:
    return DeltaEncoder(ids or [0, 1, 2], 1.0, clock)


def test_first_frame_is_full_and_repeat_sends_nothing(clock: Clock) -> None:
    enc = encoder(clock)
    assert enc.encode(RGB) == ([0, 1, 2], RGB)
    assert enc.encode(RGB) is None


def test_one_changed_led_sends_one_record(clock: Clock) -> None:
    enc = encoder(clock)
    enc.encode(RGB)
    assert enc.encode(RGB[:3] + b"\x01\x02\x03" + RGB[6:]) == ([1], b"\x01\x02\x03")


def test_changed_leds_come_back_in_ascending_order(clock: Clock) -> None:
    enc = encoder(clock)
    enc.encode(RGB)
    assert enc.encode(b"\x09\x09\x09" + RGB[3:6] + b"\x08\x08\x08") == ([0, 2], b"\x09\x09\x09\x08\x08\x08")


def test_changed_leds_carry_the_mapped_ids(clock: Clock) -> None:
    enc = encoder(clock, [5, 6, 7])
    enc.encode(RGB)
    assert enc.encode(RGB[:6] + b"\x01\x01\x01") == ([7], b"\x01\x01\x01")


def test_keyframe_at_the_interval_is_full_and_just_below_is_a_delta(clock: Clock) -> None:
    enc = encoder(clock)
    enc.encode(RGB)
    clock.t = 0.999
    assert enc.encode(RGB[:3] + b"\x01\x02\x03" + RGB[6:]) == ([1], b"\x01\x02\x03")
    clock.t = 1.0
    assert enc.encode(RGB) == ([0, 1, 2], RGB)
    clock.t = 1.5
    assert enc.encode(RGB) is None


def test_reset_makes_the_next_frame_full(clock: Clock) -> None:
    enc = encoder(clock)
    enc.encode(RGB)
    enc.reset()
    assert enc.encode(RGB) == ([0, 1, 2], RGB)
