"""Turns a paced RGB frame into extControl datagrams and sends them."""

from collections.abc import Callable, Sequence

from .const import KEYFRAME_INTERVAL
from .delta import DeltaEncoder
from .frame import build_datagrams, gamma_lut
from .udp import UdpEndpoint


class FrameSender:
    """Gamma, then delta encoding, then the datagrams; counts only frames that fully left."""

    def __init__(self, ids: Sequence[int], gamma: float, transition: int, now: Callable[[], float]) -> None:
        self._lut = gamma_lut(gamma)
        self._delta = DeltaEncoder(ids, KEYFRAME_INTERVAL, now)
        self._transition = transition
        self.endpoint: UdpEndpoint | None = None  # opened and closed by the bridge
        self.frames_sent = 0

    def reset(self) -> None:
        """Send the next frame in full."""
        self._delta.reset()

    def send(self, rgb: bytes) -> None:
        """Encode one frame and send its datagrams."""
        assert self.endpoint is not None
        if self._lut is not None:
            rgb = rgb.translate(self._lut)  # a copy: the caller's frame stays raw
        if (encoded := self._delta.encode(rgb)) is None:
            return
        failed = sum(not self.endpoint.send(d) for d in build_datagrams(*encoded, transition=self._transition))
        if failed:  # sum() sends every datagram; a frame counts only when all left
            self._delta.reset()  # the next frame goes out in full, so the lost LEDs do not stay stale
            return
        self.frames_sent += 1
