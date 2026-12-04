"""Joins the DDP assembler and the frame builder at the byte level."""

from custom_components.leafstream.ddp import DdpAssembler
from custom_components.leafstream.frame import build_datagrams
from custom_components.leafstream.mapping import IndexMapper

from .conftest import GOLDEN_DDP, GOLDEN_EXTCONTROL


def test_golden_datagram_round_trip() -> None:
    """A golden WLED push packet becomes the golden extControl datagram."""
    frame = DdpAssembler(3).feed(GOLDEN_DDP)
    assert frame is not None
    assert build_datagrams(IndexMapper(3).ids(), frame) == [GOLDEN_EXTCONTROL]
