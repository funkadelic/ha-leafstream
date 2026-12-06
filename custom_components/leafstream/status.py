"""Listener hub the bridge pushes state changes through."""

from collections.abc import Callable


class Status:
    """Entities register a callback; the bridge calls notify() on a transition."""

    def __init__(self) -> None:
        self._listeners: set[Callable[[], None]] = set()

    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Register a callback; returns its remover."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    def notify(self) -> None:
        """Call every listener."""
        for listener in tuple(self._listeners):
            listener()
