"""After a reboot recovery or a WLED count mismatch, re-read the LED count; two agreeing new reads reload the entry."""

import logging
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any, Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .client import AuthError, ConnectError, NanoleafClient
from .pacer import Clock, Handle
from .task_slot import TaskSlot

_LOGGER = logging.getLogger(__name__)

LENGTH_RECHECK_DELAY: Final = 1.0
LENGTH_RETRY_DELAY: Final = 30.0  # after a read the controller did not answer


class LengthRecheck:
    """Two GET /length reads a delay apart; at most one reload per bridge, so a stuck count cannot loop."""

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
        self._handle: Handle | None = None
        self._slot = TaskSlot(hass, entry, "leafstream length re-check")
        self._reloaded = False
        self._expected = 0

    def start(self, expected: int) -> None:
        """Read the count now, comparing it with the one the bridge was built for; a check already running wins."""
        if self._handle is not None or self._slot.running:
            return
        self._expected = expected
        self._spawn(self._first())

    def stop(self) -> bool:
        """Cancel a pending second read and any read in flight; True when that cut a check short."""
        cut = self._handle is not None or self._slot.running
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None
        self._slot.cancel()
        return cut

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        self._handle = None
        self._slot.spawn(coro)

    async def _first(self) -> None:
        if (count := await self._read()) is None or count == self._expected:
            return
        # Not back to back: a second read a moment later filters a transient answer.
        self._handle = self._clock.call_later(LENGTH_RECHECK_DELAY, lambda: self._spawn(self._second(count)))

    async def _second(self, first: int) -> None:
        if await self._read() != first or self._reloaded:
            return
        self._reloaded = True
        _LOGGER.warning("Nanoleaf controller now reports %d LEDs; reloading the entry", first)
        self._hass.config_entries.async_schedule_reload(self._entry.entry_id)

    async def _read(self) -> int | None:
        try:
            return await self._client.get_length()
        except ConnectError:
            _LOGGER.debug("Could not re-read the Nanoleaf LED count; keeping the current one for now")
            # A controller still starting up gets the whole check again, spaced out, not once per frame.
            self._handle = self._clock.call_later(LENGTH_RETRY_DELAY, lambda: self._spawn(self._first()))
        except AuthError:
            self._slot.release()
            await self._on_rejected()
        return None
