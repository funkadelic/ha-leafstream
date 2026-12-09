"""Latest-wins frame pacer that caps the send rate."""

from collections.abc import Callable
from typing import Protocol


class Handle(Protocol):
    """A scheduled callback that can be cancelled."""

    def cancel(self) -> None:
        """Cancel the callback."""


class Clock(Protocol):
    """The slice of the event loop the pacer needs."""

    def time(self) -> float:
        """Return the monotonic loop time in seconds."""

    def call_later(self, delay: float, callback: Callable[[], None], /) -> Handle:
        """Run the callback after delay seconds."""


class FramePacer:
    """Send at most one frame per interval, always the newest, holding until enabled."""

    def __init__(self, clock: Clock, send: Callable[[bytes], None], max_fps: int) -> None:
        self._clock = clock
        self._send = send
        self._interval = 1.0 / max_fps
        self._latest: bytes | None = None
        self._handle: Handle | None = None
        self._next_at = 0.0
        self._stopped = False
        self.enabled = False
        self.dropped = 0
        self.sent = 0

    def submit(self, frame: bytes) -> None:
        """Keep frame as the newest and schedule a send."""
        if self._stopped:
            return
        if self._latest is not None:
            self.dropped += 1
        self._latest = frame
        self._arm()

    def enable(self) -> None:
        """Allow sends and release any held frame."""
        self.enabled = True
        self._arm()

    def hold(self) -> None:
        """Stop sending and drop the waiting frame until enable() is called again."""
        self.enabled = False
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None
        self._latest = None

    def stop(self) -> None:
        """Hold, and refuse further sends for good."""
        self._stopped = True
        self.hold()

    def _arm(self) -> None:
        if self._stopped:
            return
        if self._handle is None and self._latest is not None and self.enabled:
            self._handle = self._clock.call_later(max(0.0, self._next_at - self._clock.time()), self._fire)

    def _fire(self) -> None:
        frame = self._latest
        if frame is None:  # only a stale fire; checked first so it leaves a re-armed handle alone
            return
        self._handle = None
        self._latest = None
        self._next_at = self._clock.time() + self._interval
        self.sent += 1
        self._send(frame)
