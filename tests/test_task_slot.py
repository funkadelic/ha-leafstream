"""Tests for the shared background task slot."""

import asyncio

from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.leafstream.const import DOMAIN
from custom_components.leafstream.task_slot import TaskSlot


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
