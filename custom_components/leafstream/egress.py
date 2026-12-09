"""Turns a paced RGB frame into extControl datagrams and sends them."""

from collections.abc import Callable, Sequence

from .const import KEYFRAME_INTERVAL
from .delta import DeltaEncoder
from .frame import build_datagrams
from .udp import UdpEndpoint


class FrameSender:
    """Delta encoding, then the datagrams; counts only frames that fully left."""

    def __init__(self, ids: Sequence[int], transition: int, now: Callable[[], float]) -> None:
        self._delta = DeltaEncoder(ids, KEYFRAME_INTERVAL, now)
        self._transition = transition
        self.endpoint: UdpEndpoint | None = None  # opened and closed by the bridge
        self.frames_sent = 0

    def reset(self) -> None:
        """Send the next frame in full."""
        self._delta.reset()

    def send(self, rgb: bytes) -> None:
        """Encode one frame and send its datagrams."""
        if self.endpoint is None:  # not reached today; drop before encoding so the frame never becomes the diff base
            return
        if (encoded := self._delta.encode(rgb)) is None:
            return
        failed = sum(not self.endpoint.send(d) for d in build_datagrams(*encoded, transition=self._transition))
        if failed:  # sum() sends every datagram; a frame counts only when all left
            self._delta.reset()  # the next frame goes out in full, so the lost LEDs do not stay stale
            return
        self.frames_sent += 1
