"""Tests for the shared background task slot."""

import asyncio
from unittest.mock import Mock

from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.leafstream.const import DOMAIN
from custom_components.leafstream.task_slot import TaskSlot

from .test_pacer import FakeClock


async def test_a_released_task_survives_a_cancel_from_its_own_hand_off(hass: HomeAssistant) -> None:
    """A task that released the slot finishes even when its hand-off cancels the slot."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    slot = TaskSlot(hass, entry, "test")
    done: list[bool] = []

    async def hand_off() -> None:
        await asyncio.sleep(0)  # tasks start eagerly; let spawn() store this one first
        assert slot.running
        slot.release()
        slot.cancel()  # the owner's stop, run inside the hand-off
        await asyncio.sleep(0)  # the stop suspends after cancelling
        done.append(True)

    assert not slot.running
    slot.spawn(hand_off())
    await hass.async_block_till_done(wait_background_tasks=True)

    assert done == [True]
    assert not slot.running


async def test_a_timer_spawns_its_task_after_the_delay_and_reads_busy_until_done(hass: HomeAssistant) -> None:
    """A pending timer reads busy but not running; its task starts once at the delay."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    clock = FakeClock()
    slot = TaskSlot(hass, entry, "test", clock)
    gate = hass.loop.create_future()
    starts: list[float] = []

    async def work() -> None:
        starts.append(clock.now)
        await gate

    slot.later(5.0, work)
    clock.advance_to(4.9)
    assert (slot.busy, slot.running, starts) == (True, False, [])

    clock.advance_to(5.0)
    assert (slot.busy, slot.running, starts) == (True, True, [5.0])

    gate.set_result(None)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not slot.busy


async def test_cancel_drops_a_pending_timer(hass: HomeAssistant) -> None:
    """Cancelling the slot cancels its timer, so the task never starts."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    clock = FakeClock()
    slot = TaskSlot(hass, entry, "test", clock)
    factory = Mock()

    slot.later(5.0, factory)
    slot.cancel()
    clock.advance_to(5.0)

    assert (slot.busy, clock.calls[0].cancelled) == (False, True)
    factory.assert_not_called()
