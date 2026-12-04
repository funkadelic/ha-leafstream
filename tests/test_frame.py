"""Frame builder tests."""

from collections.abc import Sequence

from custom_components.leafstream.frame import build_datagrams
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
