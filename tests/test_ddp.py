"""DDP parser and assembler tests."""

import logging
import struct

import pytest

from custom_components.leafstream.ddp import DdpAssembler, DdpPacket, DropReason, parse
from custom_components.leafstream.mismatch import CountMismatch

GOLDEN = bytes.fromhex("41 01 0B 01 00 00 00 00 00 09 FF 00 00 00 FF 00 00 00 FF")
RGB = bytes.fromhex("FF0000 00FF00 0000FF")


def pkt(
    payload: bytes = b"",
    *,
    flags: int = 0x41,
    data_type: int = 0x0B,
    dest: int = 1,
    offset: int = 0,
    length: int | None = None,
) -> bytes:
    """Build a DDP datagram; a timecode flag adds four timecode bytes."""
    n = len(payload) if length is None else length
    head = struct.pack(">BBBBIH", flags, 1, data_type, dest, offset, n)
    return head + (b"\x00\x00\x00\x01" if flags & 0x10 else b"") + payload


def test_golden_datagram_assembles() -> None:
    """The WLED push datagram for three LEDs yields the three RGB triples."""
    assembler = DdpAssembler(3)
    frame = assembler.feed(GOLDEN)
    assert frame == RGB
    assert assembler.feed(bytes.fromhex("41 02 0B 01 00 00 00 00 00 03 01 02 03")) == bytes.fromhex("010203") + bytes(6)
    assert frame == RGB


def test_shorter_frame_pads_with_black() -> None:
    """A short frame after a long one leaves no stale tail."""
    assembler = DdpAssembler(3)
    assert assembler.feed(pkt(RGB)) == RGB
    assert assembler.feed(pkt(b"\x01\x02\x03")) == b"\x01\x02\x03" + bytes(6)


def test_non_push_packet_holds_until_push() -> None:
    """A packet without the push flag emits nothing until a later push."""
    assembler = DdpAssembler(3)
    assert assembler.feed(pkt(b"\xaa\xbb\xcc", flags=0x40)) is None
    frame = assembler.feed(pkt(b"\xdd\xee\xff", offset=3))
    assert frame == bytes.fromhex("AABBCC DDEEFF 000000")


def test_timecode_packet_parses() -> None:
    """The timecode bytes are skipped and not counted in the length."""
    raw = bytes.fromhex("50 00 0B 01 00 00 00 00 00 03 00 00 00 01 01 02 03")
    assert parse(raw) == DdpPacket(False, 0, b"\x01\x02\x03")
    assert parse(b"\x51" + raw[1:]) == DdpPacket(True, 0, b"\x01\x02\x03")


@pytest.mark.parametrize("data_type", [0x0B, 0x01, 0x00])
def test_rgb_data_types_accepted(data_type: int) -> None:
    """Every RGB data type WLED or other senders use is accepted."""
    assert parse(pkt(b"\x01\x02\x03", data_type=data_type)) == DdpPacket(True, 0, b"\x01\x02\x03")


def test_trailing_bytes_and_sequence_ignored() -> None:
    """The payload is exactly the declared length and the sequence is unused."""
    raw = pkt(b"\x01\x02\x03") + b"junk"
    assert parse(raw) == DdpPacket(True, 0, b"\x01\x02\x03")
    assert parse(raw[:1] + b"\x7f" + raw[2:]) == parse(raw)


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (b"", DropReason.SHORT),
        (b"\x41" * 9, DropReason.SHORT),
        (pkt(flags=0x51)[:13], DropReason.SHORT),
        (pkt(b"\x01\x02\x03", flags=0x01), DropReason.VERSION),
        (pkt(b"\x01\x02\x03", flags=0x81), DropReason.VERSION),
        (pkt(b"\x01\x02\x03", flags=0x43), DropReason.QUERY_REPLY),
        (pkt(b"\x01\x02\x03", flags=0x45), DropReason.QUERY_REPLY),
        (pkt(b"\x01\x02\x03", flags=0x49), DropReason.STORAGE),
        (pkt(b"\x01\x02\x03", dest=246), DropReason.DEST_ID),
        (pkt(b"\x01\x02\x03\x04", data_type=0x1B), DropReason.DATA_TYPE),
        (pkt(b"\x00" * 1441), DropReason.OVERSIZED),
        (pkt(b"\x01\x02", length=3), DropReason.TRUNCATED),
        (pkt(b"\x01\x02", flags=0x51, length=3), DropReason.TRUNCATED),
    ],
)
def test_parse_drops(raw: bytes, reason: DropReason) -> None:
    """Each malformed packet class returns its drop reason."""
    assert parse(raw) is reason


def test_destination_255_accepted() -> None:
    """The broadcast destination is a display id too."""
    assert isinstance(parse(pkt(b"\x01\x02\x03", dest=255)), DdpPacket)


def test_max_length_accepted() -> None:
    """A payload of exactly 1440 bytes is not oversized."""
    assert isinstance(parse(pkt(b"\x00" * 1440)), DdpPacket)


def test_assembler_counts_every_drop_reason() -> None:
    """Dropped packets are counted per reason and never emit a frame."""
    assembler = DdpAssembler(3)
    assert assembler.feed(b"") is None
    assert assembler.feed(pkt(b"\x01\x02\x03", flags=0x49)) is None
    assert assembler.feed(pkt(b"\x01\x02\x03", flags=0x49)) is None
    assert assembler.drops == {DropReason.SHORT: 1, DropReason.STORAGE: 2}
    assert assembler.accepted == 0


def test_multi_packet_frame_assembles() -> None:
    """Two packets write by offset and only the push packet emits."""
    assembler = DdpAssembler(490)
    first = bytes.fromhex("40 01 0B 01 00 00 00 00 05 A0") + b"\x11" * 1440
    second = bytes.fromhex("41 02 0B 01 00 00 05 A0 00 1E") + b"\x22" * 30
    assert assembler.feed(first) is None
    frame = assembler.feed(second)
    assert frame == b"\x11" * 1440 + b"\x22" * 30
    assert len(frame) == 1470


def test_lost_packet_keeps_previous_slice() -> None:
    """A missing non-final packet leaves its slice at the previous value."""
    assembler = DdpAssembler(2)
    assembler.feed(pkt(b"\x01\x02\x03", flags=0x40))
    assembler.feed(pkt(b"\x04\x05\x06", offset=3))
    frame = assembler.feed(pkt(b"\x07\x08\x09", offset=3))
    assert frame == b"\x01\x02\x03\x07\x08\x09"


def test_packet_ending_at_buffer_end_writes_in_full() -> None:
    """A packet that ends exactly at the buffer end is not clipped."""
    assembler = DdpAssembler(2)
    assert assembler.feed(pkt(b"\x01\x02\x03", offset=3)) == b"\x00\x00\x00\x01\x02\x03"


def test_packet_starting_at_buffer_end_is_out_of_range() -> None:
    """A payload starting at the buffer end writes nothing and is counted."""
    assembler = DdpAssembler(2)
    frame = assembler.feed(pkt(b"\x01\x02\x03", offset=6, flags=0x40))
    assert frame is None
    assert assembler.drops == {DropReason.OUT_OF_RANGE: 1}
    assert assembler.accepted == 0


def test_out_of_range_push_still_emits_current_frame() -> None:
    """The push on a packet beyond the buffer still ends the frame."""
    assembler = DdpAssembler(2)
    assembler.feed(pkt(b"\x01\x02\x03\x04\x05\x06", flags=0x40))
    assert assembler.feed(pkt(b"\x09", offset=100)) == bytes(range(1, 7))
    assert assembler.drops == {DropReason.OUT_OF_RANGE: 1}


def test_partial_overrun_clips() -> None:
    """A payload crossing the buffer end is clipped and the buffer never grows."""
    assembler = DdpAssembler(2)
    frame = assembler.feed(pkt(b"\x01\x02\x03\x04\x05\x06\x07\x08", offset=3))
    assert frame == b"\x00\x00\x00\x01\x02\x03"


def test_empty_datagram_is_short() -> None:
    """A zero-byte datagram is dropped as short."""
    assembler = DdpAssembler(3)
    assert assembler.feed(b"") is None
    assert assembler.drops == {DropReason.SHORT: 1}


@pytest.mark.parametrize("offset", [0, 4, 9, 0xFFFFFFFF])
def test_header_only_push_reemits_buffer(offset: int) -> None:
    """A zero-length push is valid and re-emits the current buffer."""
    assembler = DdpAssembler(3)
    assembler.feed(GOLDEN)
    assert assembler.feed(pkt(offset=offset)) == RGB
    assert assembler.drops == {}


def test_overlapping_packets_apply_in_arrival_order() -> None:
    """Within one frame the later packet's bytes win where packets overlap."""
    assembler = DdpAssembler(2)
    assembler.feed(pkt(b"\x01\x02\x03\x04", flags=0x40))
    frame = assembler.feed(pkt(b"\xaa\xbb", offset=2))
    assert frame == b"\x01\x02\xaa\xbb\x00\x00"


def test_larger_wled_warns_once_clipped(caplog: pytest.LogCaptureFixture) -> None:
    """A WLED with more LEDs than the controller logs one clipped warning."""
    assembler = DdpAssembler(2, on_length=CountMismatch(0, 2, lambda: True).check)
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            frame = assembler.feed(pkt(b"\x01" * 12))
    assert frame == b"\x01" * 6
    assert len(caplog.records) == 1
    message = caplog.records[0].getMessage()
    assert "4" in message
    assert "2" in message
    assert message.endswith("the difference is clipped. If the controller's count is right, set WLED's LED count to 2")


def test_smaller_wled_warns_once_padded(caplog: pytest.LogCaptureFixture) -> None:
    """A WLED with fewer LEDs than the controller logs one padded warning."""
    assembler = DdpAssembler(4, on_length=CountMismatch(0, 4, lambda: True).check)
    with caplog.at_level(logging.WARNING):
        frame = assembler.feed(pkt(b"\x01" * 6))
        assembler.feed(pkt(b"\x01" * 6))
    assert frame == b"\x01" * 6 + b"\x00" * 6
    assert len(caplog.records) == 1
    assert "the difference is padded with black. " in caplog.records[0].getMessage()


def test_matching_led_count_does_not_warn(caplog: pytest.LogCaptureFixture) -> None:
    """No warning when the counts match, and none for a zero-length push."""
    assembler = DdpAssembler(3)
    with caplog.at_level(logging.WARNING):
        assembler.feed(GOLDEN)
        assembler.feed(pkt())
    assert not caplog.records


def test_a_different_mismatched_count_warns_again(caplog: pytest.LogCaptureFixture) -> None:
    """Each new WLED count gets its own warning; repeating one does not."""
    assembler = DdpAssembler(2, on_length=CountMismatch(0, 2, lambda: True).check)
    with caplog.at_level(logging.WARNING):
        for leds in (4, 4, 3, 3, 4):
            assembler.feed(pkt(b"\x01" * 3 * leds))
    assert [r.getMessage().split(" LEDs")[0] for r in caplog.records] == ["WLED sends 4", "WLED sends 3", "WLED sends 4"]
