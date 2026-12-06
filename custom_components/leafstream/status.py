"""Listener hub the bridge pushes state changes through, and the controller's availability."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .client import AuthError, ConnectError, NanoleafClient
from .ddp import BENIGN_DROPS, DropReason
from .pacer import Clock, Handle

if TYPE_CHECKING:
    from .udp import UdpEndpoint

_LOGGER = logging.getLogger(__name__)

PROBE_INTERVAL: Final = 30.0
MISS_THRESHOLD: Final = 3


class Status:
    """Entities register a callback; the bridge calls notify() on a transition."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: NanoleafClient,
        on_rejected: Callable[[], Awaitable[None]],
        *,
        clock: Clock | None = None,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._client = client
        self._on_rejected = on_rejected
        self._clock: Clock = clock or hass.loop
        self._listeners: set[Callable[[], None]] = set()
        self.available = True
        self._misses = 0
        self._last_ok = self._clock.time()  # setup just read the controller
        self._handle: Handle | None = None
        self._task: asyncio.Task[None] | None = None

    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Register a callback; returns its remover."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    def notify(self) -> None:
        """Call every listener; one that raises must not end the probe or poll loops."""
        for listener in tuple(self._listeners):
            try:
                listener()
            except Exception as err:
                _LOGGER.warning("A status listener raised %s", type(err).__name__)

    def ok(self) -> None:
        """A read succeeded: reset the misses, and come back if unavailable."""
        self._last_ok = self._clock.time()
        self._misses = 0
        if not self.available:
            self.available = True
            _LOGGER.info("Nanoleaf controller is reachable again")
            self.notify()

    def miss(self) -> None:
        """A read failed: unavailable on the third miss in a row."""
        self._misses += 1
        if self._misses >= MISS_THRESHOLD and self.available:
            self.available = False
            _LOGGER.info("Nanoleaf controller is unreachable")
            self.notify()

    def start(self) -> None:
        """Begin the idle liveness probe, unless already running."""
        if self._handle is not None or (self._task is not None and not self._task.done()):
            return
        self._schedule()

    def stop(self) -> None:
        """Cancel the pending tick and any probe in flight."""
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None
        if self._task is not None:
            self._task.cancel()
            self._task = None

    def _schedule(self) -> None:
        self._handle = self._clock.call_later(PROBE_INTERVAL, self._tick)

    def _tick(self) -> None:
        self._handle = None
        if self._clock.time() - self._last_ok < PROBE_INTERVAL:
            self._schedule()  # a recent read already proves liveness
            return
        self._task = self._entry.async_create_background_task(self._hass, self._probe(), "leafstream probe")

    async def _probe(self) -> None:
        try:
            await self._client.get_state()
        except AuthError:
            self._task = None  # the bridge's stop would otherwise cancel this probe mid-handoff
            await self._on_rejected()
            return
        except ConnectError:
            self.miss()
        else:
            self.ok()
        self._schedule()


def fault_counts(
    drops: Mapping[DropReason, int], listener: UdpEndpoint | None, sender: UdpEndpoint | None, enable_failures: int
) -> dict[str, int]:
    """Fault counts by cause: benign drops are left out, and filtered foreign packets never reach here."""
    counts = {f"ddp_{reason}": n for reason, n in drops.items() if reason not in BENIGN_DROPS}
    counts["udp_listener"] = listener.errors if listener else 0
    counts["udp_sender"] = sender.errors if sender else 0
    counts["enable_failures"] = enable_failures
    return counts
