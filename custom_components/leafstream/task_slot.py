"""One entry background task per owner: spawn, check, cancel, and release before a hand-off."""

import asyncio
from collections.abc import Coroutine
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant


class TaskSlot:
    """Holds at most one background task the owner cancels on stop."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, name: str) -> None:
        self._hass = hass
        self._entry = entry
        self._name = name
        self._task: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        """Whether a task is in flight (tasks may start eagerly, so the owner checks done(), not a flag)."""
        return self._task is not None and not self._task.done()

    def spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        """Start the coroutine as the slot's task, cancelling any task still in it."""
        self.cancel()
        self._task = self._entry.async_create_background_task(self._hass, coro, self._name)

    def cancel(self) -> None:
        """Cancel the task in flight, if any, and forget it."""
        if self._task is not None:
            self._task.cancel()
            self._task = None

    def release(self) -> None:
        """Forget the task without cancelling it; called by the task before a hand-off that may stop its owner.

        Only after the task's first await: an eager start stores the task after that point.
        """
        self._task = None
