"""DDP parser and assembler tests."""

from custom_components.leafstream.ddp import DdpAssembler

GOLDEN = bytes.fromhex("41 01 0B 01 00 00 00 00 00 09 FF 00 00 00 FF 00 00 00 FF")


def test_golden_datagram_assembles() -> None:
    """The WLED push datagram for three LEDs yields the three RGB triples."""
    assembler = DdpAssembler(3)
    frame = assembler.feed(GOLDEN)
    assert frame == bytes.fromhex("FF0000 00FF00 0000FF")
    assembler.feed(bytes.fromhex("41 02 0B 01 00 00 00 00 00 03 01 02 03"))
    assert frame == bytes.fromhex("FF0000 00FF00 0000FF")


def test_non_push_packet_holds_until_push() -> None:
    """A packet without the push flag emits nothing until a later push."""
    assembler = DdpAssembler(3)
    assert assembler.feed(bytes.fromhex("40 01 0B 01 00 00 00 00 00 03 AA BB CC")) is None
    frame = assembler.feed(bytes.fromhex("41 02 0B 01 00 00 00 03 00 03 DD EE FF"))
    assert frame == bytes.fromhex("AABBCC DDEEFF 000000")
