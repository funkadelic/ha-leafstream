"""After a reboot recovery or a WLED count mismatch, re-read the LED count; two agreeing new reads reload the entry."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any, Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .client import AuthError, ConnectError, NanoleafClient
from .pacer import Clock, Handle

_LOGGER = logging.getLogger(__name__)

LENGTH_RECHECK_DELAY: Final = 1.0


class LengthRecheck:
    """Two GET /length reads a delay apart; at most one reload per bridge, so a stuck count cannot loop."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: NanoleafClient,
        on_rejected: Callable[[], Awaitable[None]],
        *,
        on_unanswered: Callable[[], None] = lambda: None,
        clock: Clock | None = None,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._client = client
        self._on_rejected = on_rejected
        self._on_unanswered = on_unanswered
        self._clock: Clock = clock or hass.loop
        self._handle: Handle | None = None
        self._task: asyncio.Task[None] | None = None
        self._reloaded = False

    def start(self, expected: int) -> None:
        """Read the count now, comparing it with the one the bridge was built for; a check already running wins."""
        if self._handle is not None or (self._task is not None and not self._task.done()):
            return
        self._spawn(self._first(expected))

    def stop(self) -> bool:
        """Cancel a pending second read and any read in flight; True when that cut a check short."""
        cut = self._handle is not None or (self._task is not None and not self._task.done())
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None
        if self._task is not None:
            self._task.cancel()
            self._task = None
        return cut

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        self._handle = None
        self._task = self._entry.async_create_background_task(self._hass, coro, "leafstream length re-check")

    async def _first(self, expected: int) -> None:
        if (count := await self._read()) is None or count == expected:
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
            _LOGGER.debug("Could not re-read the Nanoleaf LED count; keeping the current one")
            self._on_unanswered()
        except AuthError:
            self._task = None  # the bridge's stop would otherwise cancel this read mid-handoff
            await self._on_rejected()
        return None
