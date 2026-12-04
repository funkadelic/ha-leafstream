"""Lazy display enable: the first frame turns extControl streaming on."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .client import NanoleafClient

RETRY_COOLDOWN: Final = 5.0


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
        self._stopped = False
        self._next_at = 0.0
        self._task: asyncio.Task[None] | None = None

    def on_frame(self) -> None:
        """Called per emitted frame; starts an enable attempt when one is due."""
        if self._stopped or self.enabled or self._task is not None or self._clock() < self._next_at:
            return
        self._task = self._entry.async_create_background_task(self._hass, self._run(), "leafstream enable streaming")

    async def _run(self) -> None:
        """Send the display PUT and report success."""
        try:
            await self._client.enable_streaming()
            self.enabled = True
            self._on_enabled()
        finally:
            self._task = None
