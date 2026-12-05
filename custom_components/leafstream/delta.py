"""Delta encoder: sends only the LEDs that changed since the last frame sent."""

from collections.abc import Callable, Sequence


class DeltaEncoder:
    """Diffs each frame against the last one sent, with a periodic full frame."""

    def __init__(self, ids: Sequence[int], interval: float, now: Callable[[], float]) -> None:
        self._ids = ids
        self._interval = interval
        self._now = now

    def reset(self) -> None:
        """Forget the last frame so the next one is sent in full."""
        raise NotImplementedError

    def encode(self, rgb: bytes) -> tuple[Sequence[int], bytes] | None:
        """Return the ids and bytes to send, or None when nothing changed."""
        raise NotImplementedError
