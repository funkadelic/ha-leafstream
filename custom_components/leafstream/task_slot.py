"""One entry background task and one timer per owner: spawn, schedule, check, cancel, and release before a hand-off."""

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .pacer import Clock, Handle


class TaskSlot:
    """Holds at most one background task and one timer that starts it; the owner cancels both on stop."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, name: str, clock: Clock | None = None) -> None:
        self._hass = hass
        self._entry = entry
        self._name = name
        self._clock: Clock = clock or hass.loop
        self._handle: Handle | None = None
        self._task: asyncio.Task[None] | None = None

    @property
    def busy(self) -> bool:
        """Whether a timer is pending or a task is in flight."""
        return self._handle is not None or self.running

    @property
    def running(self) -> bool:
        """Whether a task is in flight (tasks may start eagerly, so the owner checks done(), not a flag)."""
        return self._task is not None and not self._task.done()

    def spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        """Start the coroutine as the slot's task, cancelling any timer and task still in it."""
        self.cancel()
        self._task = self._entry.async_create_background_task(self._hass, coro, self._name)

    def later(self, delay: float, factory: Callable[[], Coroutine[Any, Any, None]]) -> None:
        """Spawn factory() after delay; leaves the task in flight alone, so a task can schedule its next tick."""
        self._handle = self._clock.call_later(delay, lambda: self.spawn(factory()))

    def cancel(self) -> None:
        """Cancel the pending timer and the task in flight, if any, and forget them."""
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None
        if self._task is not None:
            self._task.cancel()
            self._task = None

    def release(self) -> None:
        """Forget the task without cancelling it; called by the task before a hand-off that may stop its owner.

        Only after the task's first await: an eager start stores the task after that point.
        """
        self._task = None
