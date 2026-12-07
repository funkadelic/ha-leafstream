"""DDP assembler padding and LED-count warning edges."""

import logging

import pytest

from custom_components.leafstream.ddp import DdpAssembler

from .test_ddp import pkt


def test_a_one_byte_frame_is_padded_with_black() -> None:
    assembler = DdpAssembler(3)
    assert assembler.feed(pkt(b"\xff" * 9)) == b"\xff" * 9
    assert assembler.feed(pkt(b"\x07")) == b"\x07" + bytes(8)


def test_a_partial_trailing_led_does_not_warn(caplog: pytest.LogCaptureFixture) -> None:
    """Seven bytes still floor to the controller's two LEDs."""
    assembler = DdpAssembler(2)
    with caplog.at_level(logging.WARNING):
        frame = assembler.feed(pkt(b"\x01" * 7))
    assert frame == b"\x01" * 6
    assert not caplog.records
