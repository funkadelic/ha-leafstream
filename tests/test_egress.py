"""Tests for the frame sender."""

from unittest.mock import Mock

from custom_components.leafstream.egress import FrameSender


def test_a_send_with_no_endpoint_drops_the_frame_and_keeps_the_delta_base() -> None:
    """With no endpoint the frame is dropped, so the same frame later still goes out."""
    sender = FrameSender([0], 0, lambda: 0.0)
    rgb = b"\x01\x02\x03"
    sender.send(rgb)
    assert sender.frames_sent == 0

    sender.endpoint = endpoint = Mock()
    endpoint.send.return_value = True
    sender.send(rgb)
    assert endpoint.send.call_count == 1
    assert sender.frames_sent == 1
