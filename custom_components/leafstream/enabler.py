"""Lazy display enable: the first frame turns extControl streaming on."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .client import AuthError, ConnectError, NanoleafClient

_LOGGER = logging.getLogger(__name__)

BACKOFF_BASE: Final = 5.0
BACKOFF_MAX: Final = 60.0


class StreamEnabler:
    """Start at most one background display PUT, and none once enabled."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: NanoleafClient,
        on_enabled: Callable[[], None],
        on_rejected: Callable[[], Awaitable[None]],
        *,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._client = client
        self._on_enabled = on_enabled
        self._on_rejected = on_rejected
        self._clock = clock or hass.loop.time
        self.enabled = False
        self.failures = 0  # failed display PUTs (incl. a rejected token), for the Errors sensor
        self._stopped = False
        self._next_at = 0.0
        self._failing = False
        self._delay = BACKOFF_BASE
        self._task: asyncio.Task[None] | None = None

    def reset(self, *, forget_backoff: bool = False) -> None:
        """Forget the enabled state and cancel any in-flight PUT; a failure backoff holds unless forgotten."""
        self.enabled = False
        if forget_backoff:
            self._next_at = 0.0
            self._delay = BACKOFF_BASE
        if self._task is not None:
            self._task.cancel()
            self._task = None

    def stop(self) -> None:
        """Cancel any in-flight PUT and start no more."""
        self._stopped = True
        self.reset()

    def on_frame(self) -> None:
        """Called per emitted frame; starts an enable attempt when one is due."""
        if self._stopped or self.enabled or self._running or self._clock() < self._next_at:
            return
        self._task = self._entry.async_create_background_task(self._hass, self._run(), "leafstream enable streaming")

    @property
    def _running(self) -> bool:
        """Whether an attempt is in flight (tasks may start eagerly, so no reset inside the task)."""
        return self._task is not None and not self._task.done()

    def _next_attempt(self, now: float) -> float:
        """When the next attempt may start after a failure; the delay doubles up to the cap."""
        delay, self._delay = self._delay, min(self._delay * 2, BACKOFF_MAX)
        return now + delay

    async def _run(self) -> None:
        """Send the display PUT and handle the outcome."""
        try:
            await self._client.enable_streaming()
        except AuthError:
            self.failures += 1
            self._stopped = True
            self._task = None  # a reset() during the hand-off would otherwise cancel it
            await self._on_rejected()
        except ConnectError:
            self.failures += 1
            self._next_at = self._next_attempt(self._clock())
            level = logging.DEBUG if self._failing else logging.WARNING  # warn once per failing streak
            _LOGGER.log(level, "Could not turn on Nanoleaf streaming; will retry")
            self._failing = True
        else:
            if self._failing:
                _LOGGER.info("Nanoleaf streaming enabled after earlier failures")
            self._failing = False
            self._delay = BACKOFF_BASE
            self.enabled = True
            self._on_enabled()
