"""DDP assembler LED ranges and their frame-length log rules."""

import logging
from unittest.mock import Mock

import pytest

from custom_components.leafstream.ddp import DdpAssembler

from .test_ddp import pkt

LOGGER = "custom_components.leafstream.ddp"
TEXT = (
    "WLED sends %d LEDs but the controller has %d: the difference is %s. "
    "If the controller's count is right, set WLED's LED count to %d"
)
OFFSET_TEXT = (
    "WLED sends %d LEDs but this controller's range needs %d: the difference is %s. "
    "If the controller's count is right, set WLED's LED count to %d"
)
RANGE = "WLED sends %d LEDs and this controller's range needs %d: the rest is for the other controllers"


def leds(n: int) -> bytes:
    """A frame of n LEDs whose bytes count up, so a slice shows where it started."""
    return bytes(range(1, 3 * n + 1))


def test_feed_emits_only_the_entrys_leds() -> None:
    """The range's LEDs come out, from a buffer sized to the range end and no more."""
    assembler = DdpAssembler(3, first_led=2)
    assert assembler.feed(pkt(leds(5))) == leds(5)[6:]
    assert len(assembler._buffer) == 15


def test_a_short_frame_pads_the_rest_of_the_range_with_black() -> None:
    assembler = DdpAssembler(3, first_led=2)
    assert assembler.feed(pkt(leds(3))) == leds(3)[6:] + bytes(6)


def test_a_frame_that_ends_before_the_range_is_all_black() -> None:
    assembler = DdpAssembler(3, first_led=5)
    assert assembler.feed(pkt(leds(2))) == bytes(9)


def test_a_header_only_push_re_emits_the_slice() -> None:
    assembler = DdpAssembler(2, first_led=1)
    first = assembler.feed(pkt(leds(3)))
    assert first == leds(3)[3:]
    assert assembler.feed(pkt()) == first


@pytest.mark.parametrize(
    ("first_led", "sole", "wled", "level", "args"),
    [
        (1, True, 6, logging.WARNING, (OFFSET_TEXT, 6, 3, "clipped", 3)),
        (1, True, 2, logging.WARNING, (OFFSET_TEXT, 2, 3, "padded with black", 3)),
        (0, False, 6, logging.DEBUG, (RANGE, 6, 2)),
        (0, False, 1, logging.WARNING, (TEXT, 1, 2, "padded with black", 2)),
        (2, False, 3, logging.WARNING, (OFFSET_TEXT, 3, 4, "padded with black", 4)),
        (0, True, 6, logging.WARNING, (TEXT, 6, 2, "clipped", 2)),
    ],
)
def test_frame_length_log_rules(
    caplog: pytest.LogCaptureFixture, first_led: int, sole: bool, wled: int, level: int, args: tuple[object, ...]
) -> None:
    """A mismatched frame calls back once and logs once, at the level the entry's situation calls for."""
    on_mismatch = Mock()
    assembler = DdpAssembler(2, on_mismatch, first_led=first_led, sole=lambda: sole)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assembler.feed(pkt(leds(wled)))
        assembler.feed(pkt(leds(wled)))
    assert [(r.levelno, r.msg, *r.args) for r in caplog.records] == [(level, *args)]
    assert on_mismatch.call_count == 2


def test_a_frame_ending_at_the_range_end_is_silent(caplog: pytest.LogCaptureFixture) -> None:
    on_mismatch = Mock()
    assembler = DdpAssembler(2, on_mismatch, first_led=3, sole=lambda: False)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assembler.feed(pkt(leds(5)))
    assert not caplog.records
    on_mismatch.assert_not_called()


def test_losing_the_other_entries_turns_a_quiet_clip_into_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    """A longer frame logged at debug while siblings existed still warns once they are gone."""
    sole = False
    assembler = DdpAssembler(2, sole=lambda: sole)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assembler.feed(pkt(leds(4)))
        sole = True
        assembler.feed(pkt(leds(4)))
        assembler.feed(pkt(leds(4)))
    assert [r.levelno for r in caplog.records] == [logging.DEBUG, logging.WARNING]


def test_on_length_reports_the_count_of_each_push_that_carries_leds() -> None:
    """Called once for every push that carries LEDs, whatever its length; never for other packets."""
    on_length = Mock()
    assembler = DdpAssembler(2, first_led=3, on_length=on_length)
    assembler.feed(pkt(leds(5), flags=0x40))
    assembler.feed(pkt(flags=0x40))
    on_length.assert_not_called()
    DdpAssembler(2, first_led=3, on_length=on_length).feed(pkt())
    on_length.assert_not_called()
    assembler.feed(pkt(leds(5)))
    on_length.assert_called_once_with(5)
    assembler.feed(pkt(leds(8)))
    assert [call.args for call in on_length.call_args_list] == [(5,), (8,)]
