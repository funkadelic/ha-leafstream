"""Enabler, watcher and length re-check edge behavior."""

import asyncio
import logging
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.watcher import POLL_INTERVAL

from .test_enabler import Clock, _enabler, _frame, _puts, _script
from .test_recovery import make as make_recheck
from .test_watcher import make, tick


async def test_a_stopped_enabler_starts_nothing(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    _script(aioclient_mock, [204])
    enabler = _enabler(hass, Clock(), Mock(), AsyncMock())

    enabler.stop()
    await _frame(hass, enabler)

    assert (_puts(aioclient_mock), enabler.enabled) == (0, False)


async def test_forgetting_the_backoff_retries_at_once(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    _script(aioclient_mock, [500, 204])
    clock = Clock()
    clock.now = 0.0
    enabler = _enabler(hass, clock, Mock(), AsyncMock())

    await _frame(hass, enabler)
    clock.now = 0.5
    enabler.reset(forget_backoff=True)
    await _frame(hass, enabler)

    assert (_puts(aioclient_mock), enabler.enabled) == (2, True)


async def test_failures_add_up_across_error_kinds(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    _script(aioclient_mock, [500, 401])
    clock = Clock()
    enabler = _enabler(hass, clock, Mock(), AsyncMock())

    await _frame(hass, enabler)
    clock.now += 5
    await _frame(hass, enabler)

    assert enabler.failures == 2


async def test_a_failure_after_a_success_warns_again(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    _script(aioclient_mock, [204, 500])
    caplog.set_level(logging.DEBUG, logger="custom_components.leafstream.enabler")
    enabler = _enabler(hass, Clock(), Mock(), AsyncMock())

    await _frame(hass, enabler)
    enabler.reset()
    await _frame(hass, enabler)

    assert [r.levelno for r in caplog.records] == [logging.WARNING]


async def test_restarting_mid_poll_adds_no_extra_poll(hass: HomeAssistant) -> None:
    clock, _verdict, client, sw = make(hass, ["", "", ""])
    gate: asyncio.Future[None] = asyncio.get_running_loop().create_future()
    reads = 0

    async def get_state() -> tuple[bool, str]:
        nonlocal reads
        reads += 1
        if reads == 1:
            await gate
        return True, "effect"

    client.get_state.side_effect = get_state
    clock.advance_to(POLL_INTERVAL)
    await asyncio.sleep(0)
    sw.start()
    gate.set_result(None)
    await hass.async_block_till_done(wait_background_tasks=True)
    await tick(hass, clock)

    assert reads == 2
    sw.stop()


async def test_stopping_a_read_in_flight_reports_it_cut_short(hass: HomeAssistant) -> None:
    gate: asyncio.Future[int] = asyncio.get_running_loop().create_future()
    _clock, client, _rejected, check = make_recheck(hass, [])

    async def get_length() -> int:
        return await gate

    client.get_length.side_effect = get_length

    check.start(10)
    await asyncio.sleep(0)

    assert check.stop() is True
    assert check.stop() is False
    assert client.get_length.await_count == 1
