"""Delta encoder: sends only the LEDs that changed since the last frame sent."""

from collections.abc import Callable, Sequence


class DeltaEncoder:
    """Diffs each frame against the last one sent, with a periodic full frame."""

    def __init__(self, ids: Sequence[int], interval: float, now: Callable[[], float]) -> None:
        self._ids = ids
        self._interval = interval
        self._now = now
        self._last: bytes | None = None
        self._keyed_at = 0.0

    def reset(self) -> None:
        """Forget the last frame so the next one is sent in full."""
        self._last = None

    def encode(self, rgb: bytes) -> tuple[Sequence[int], bytes] | None:
        """Return the ids and bytes to send, or None when nothing changed."""
        now, last, self._last = self._now(), self._last, rgb
        if last is None or now - self._keyed_at >= self._interval:
            self._keyed_at = now
            return self._ids, rgb
        changed = [i for i in range(len(self._ids)) if rgb[3 * i : 3 * i + 3] != last[3 * i : 3 * i + 3]]
        if not changed:
            return None
        return [self._ids[i] for i in changed], b"".join(rgb[3 * i : 3 * i + 3] for i in changed)
