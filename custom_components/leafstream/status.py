"""Listener hub the bridge pushes state changes through."""

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from .ddp import BENIGN_DROPS, DropReason

if TYPE_CHECKING:
    from .udp import UdpEndpoint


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


def fault_counts(
    drops: Mapping[DropReason, int], listener: UdpEndpoint | None, sender: UdpEndpoint | None, enable_failures: int
) -> dict[str, int]:
    """Fault counts by cause: benign drops are left out, and filtered foreign packets never reach here."""
    counts = {f"ddp_{reason}": n for reason, n in drops.items() if reason not in BENIGN_DROPS}
    counts["udp_listener"] = listener.errors if listener else 0
    counts["udp_sender"] = sender.errors if sender else 0
    counts["enable_failures"] = enable_failures
    return counts
