"""Polls the controller while streaming to notice a reboot, a scene or color pick, or the lights switched off."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from enum import StrEnum
from typing import Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .client import AuthError, ConnectError, NanoleafClient
from .pacer import Clock, Handle

_LOGGER = logging.getLogger(__name__)

POLL_INTERVAL: Final = 5.0
# Poll sooner after a failure so the second failure lands well inside a reboot.
RETRY_INTERVAL: Final = 2.5


class Verdict(StrEnum):
    """What a poll says about the stream."""

    OK = "ok"
    YIELD = "yield"
    REENABLE = "reenable"


def classify(select: str, mode: str, on: bool, gap_seen: bool) -> Verdict:
    """Lights off yields; after two failed polls in a row a lit controller rebooted; a scene or a solid color yields."""
    if not on:
        return Verdict.YIELD
    if gap_seen:
        return Verdict.REENABLE  # checked before the select: solid color also reads empty
    if select:
        return Verdict.YIELD
    # Color or white set from another app; an unknown mode keeps streaming rather than stop a working stream.
    return Verdict.YIELD if mode in ("hs", "ct") else Verdict.OK


class StreamWatcher:
    """A self-rescheduling poll; the next tick is set only after the previous poll completes."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: NanoleafClient,
        on_verdict: Callable[[Verdict], None],
        on_rejected: Callable[[], Awaitable[None]],
        *,
        clock: Clock | None = None,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._client = client
        self._on_verdict = on_verdict
        self._on_rejected = on_rejected
        self._clock: Clock = clock or hass.loop
        self._handle: Handle | None = None
        self._task: asyncio.Task[None] | None = None
        self._gap_seen = False
        self._fails = 0
        self._off_reads = 0

    def start(self) -> None:
        """Begin polling, unless already polling."""
        if self._handle is not None or (self._task is not None and not self._task.done()):
            return
        self._gap_seen = False
        self._fails = 0
        self._off_reads = 0
        self._schedule()

    def stop(self) -> None:
        """Cancel the pending tick and any poll in flight."""
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None
        if self._task is not None:
            self._task.cancel()
            self._task = None

    def _schedule(self, retry: bool = False) -> None:
        self._handle = self._clock.call_later(RETRY_INTERVAL if retry else POLL_INTERVAL, self._tick)

    def _tick(self) -> None:
        self._handle = None
        self._task = self._entry.async_create_background_task(self._hass, self._poll(), "leafstream poll")

    async def _poll(self) -> None:
        try:
            on, mode = await self._client.get_state()
            select = await self._client.get_effect_select()
        except AuthError:
            self._task = None  # the bridge's stop would otherwise cancel this poll mid-handoff
            await self._on_rejected()
            return
        except ConnectError:
            self._fails += 1
            self._gap_seen = self._gap_seen or self._fails >= 2  # one slow poll is not a reboot
            _LOGGER.debug("Nanoleaf poll failed; the controller may be rebooting")
            self._schedule(retry=True)
            return
        self._fails = 0
        self._off_reads = 0 if on else self._off_reads + 1
        if self._off_reads == 1:  # state settles after a change; yield only on two off reads in a row
            self._schedule()
            return
        verdict = classify(select, mode, on, self._gap_seen)
        if verdict is Verdict.OK:
            self._schedule()
            return
        self._task = None  # so a stop() from the verdict does not cancel this poll
        self._on_verdict(verdict)
