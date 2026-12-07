"""Idle release: when WLED goes quiet the bridge lets go of the lights."""

import asyncio
from collections.abc import Callable
from unittest.mock import Mock

import pytest
from homeassistant.const import CONF_PORT
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream import bridge
from custom_components.leafstream.idle import IDLE_TIMEOUT, IdleTimer

from .conftest import GOLDEN_DDP, calls
from .test_bridge import load, send_ddp
from .test_pacer import FakeClock

pytestmark = pytest.mark.usefixtures("socket_enabled")

IDLE = 0.3


def fake_idle(monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    """Bridges built after this run their idle timer on a clock that moves only when the test advances it."""
    clock = FakeClock()
    monkeypatch.setattr(bridge, "IdleTimer", lambda _loop, timeout, on_idle: IdleTimer(clock, timeout, on_idle))
    return clock


def sent(entry: MockConfigEntry) -> int:
    return int(entry.runtime_data.bridge._pacer.sent)


async def until(hass: HomeAssistant, done: Callable[[], bool]) -> None:
    """Wait for a loopback datagram, display PUT and paced send to land."""
    for _ in range(100):
        if done():
            break
        await asyncio.sleep(0.01)
    assert done()
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_quiet_wled_releases_then_next_frame_takes_back(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After the idle timeout nothing reaches the controller; the next frame sends a fresh PUT."""
    monkeypatch.setattr(bridge, "IDLE_TIMEOUT", IDLE)
    entry = await load(hass, aioclient_mock)
    port = entry.data[CONF_PORT]

    await send_ddp(port, GOLDEN_DDP)
    await until(hass, lambda: sent(entry) == 1)
    assert calls(aioclient_mock, "PUT", "/effects") == 1

    await asyncio.sleep(IDLE + 0.1)
    before = (sent(entry), len(aioclient_mock.mock_calls))
    await asyncio.sleep(0.3)
    assert before == (sent(entry), len(aioclient_mock.mock_calls))

    await send_ddp(port, GOLDEN_DDP)
    await until(hass, lambda: sent(entry) == 2)
    assert calls(aioclient_mock, "PUT", "/effects") == 2
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_frames_inside_the_timeout_defer_the_release(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A gap shorter than the timeout never releases, even once the first deadline has passed."""
    clock = fake_idle(monkeypatch)
    entry = await load(hass, aioclient_mock)
    port = entry.data[CONF_PORT]

    await send_ddp(port, GOLDEN_DDP)
    await until(hass, lambda: sent(entry) == 1)
    for frame in (2, 3):
        clock.advance_to(clock.now + IDLE_TIMEOUT * 2 / 3)
        await send_ddp(port, GOLDEN_DDP)
        await until(hass, lambda n=frame: sent(entry) == n)
    clock.advance_to(clock.now + IDLE_TIMEOUT * 2 / 3)
    assert calls(aioclient_mock, "PUT", "/effects") == 1

    clock.advance_to(clock.now + IDLE_TIMEOUT)
    await send_ddp(port, GOLDEN_DDP)
    await until(hass, lambda: calls(aioclient_mock, "PUT", "/effects") == 2)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_paused_frames_idle_out_and_the_held_frame_is_dropped(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Resuming after the idle release sends nothing until WLED sends a new frame."""
    monkeypatch.setattr(bridge, "IDLE_TIMEOUT", 0.2)
    monkeypatch.setattr(bridge, "HELD_MAX_AGE", 10.0)
    entry = await load(hass, aioclient_mock)
    entry.runtime_data.bridge.set_paused(True)

    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await asyncio.sleep(0.5)
    entry.runtime_data.bridge.set_paused(False)
    await hass.async_block_till_done(wait_background_tasks=True)
    await asyncio.sleep(0.1)
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (0, 0)

    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await until(hass, lambda: sent(entry) == 1)
    assert await hass.config_entries.async_unload(entry.entry_id)


def test_the_idle_check_reschedules_for_the_remainder_then_fires() -> None:
    clock, idle = FakeClock(), Mock()
    timer = IdleTimer(clock, 3.0, idle)
    timer.touch()
    clock.now = 1.5
    timer.touch()
    clock.now = 3.0
    clock.calls[0].callback()
    idle.assert_not_called()
    assert [h.delay for h in clock.calls] == [3.0, 1.5]

    clock.now = 4.5
    clock.calls[1].callback()
    idle.assert_called_once_with()


def test_the_idle_check_fires_exactly_at_the_deadline_without_rescheduling() -> None:
    clock, idle = FakeClock(), Mock()
    timer = IdleTimer(clock, 3.0, idle)
    timer.touch()
    clock.now = 3.0
    clock.calls[0].callback()
    idle.assert_called_once_with()
    assert len(clock.calls) == 1
