"""Idle detection: fires once when no frame has arrived for the timeout."""

from collections.abc import Callable
from typing import Final

from .pacer import Clock, Handle

IDLE_TIMEOUT: Final = 3.0


class IdleTimer:
    """One re-checking timer instead of a timer per frame."""

    def __init__(self, clock: Clock, timeout: float, on_idle: Callable[[], None]) -> None:
        self._clock = clock
        self._timeout = timeout
        self._on_idle = on_idle
        self._last = 0.0
        self._handle: Handle | None = None

    def touch(self) -> None:
        """Record a frame and make sure a check is pending."""
        self._last = self._clock.time()
        if self._handle is None:
            self._handle = self._clock.call_later(self._timeout, self._check)

    def cancel(self) -> None:
        """Drop the pending check."""
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None

    def _check(self) -> None:
        self._handle = None
        remaining = self._last + self._timeout - self._clock.time()
        if remaining > 0:
            self._handle = self._clock.call_later(remaining, self._check)
        else:
            self._on_idle()
