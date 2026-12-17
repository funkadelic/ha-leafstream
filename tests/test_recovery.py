"""Tests for the LED count re-check after a reboot recovery."""

import asyncio
import logging
from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import aiohttp
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream import egress, recovery, watcher
from custom_components.leafstream.client import AuthError, ConnectError
from custom_components.leafstream.const import DOMAIN
from custom_components.leafstream.recovery import LENGTH_RECHECK_DELAY, LENGTH_RETRY_DELAY, LengthRecheck
from custom_components.leafstream.watcher import Verdict

from .conftest import calls, ddp_port
from .test_bridge import load, send_ddp
from .test_pacer import FakeClock
from .test_switch import settle
from .test_watcher import FRAME, ON, SCENE, played_out, script


@pytest.fixture
def reload(hass: HomeAssistant) -> Iterator[Mock]:
    with patch.object(hass.config_entries, "async_schedule_reload") as mock:
        yield mock


def make(hass: HomeAssistant, lengths: list[Any]) -> tuple[FakeClock, AsyncMock, AsyncMock, LengthRecheck]:
    """A re-check on a fake clock whose client answers GET /length in order."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    client = AsyncMock()
    client.get_length.side_effect = lengths
    clock, on_rejected = FakeClock(), AsyncMock()
    return clock, client, on_rejected, LengthRecheck(hass, entry, client, on_rejected, clock=clock)


async def run(hass: HomeAssistant, clock: FakeClock, check: LengthRecheck, expected: int = 10) -> None:
    """Start, then let a spaced second read fire."""
    check.start(expected)
    await hass.async_block_till_done(wait_background_tasks=True)
    clock.advance_to(clock.now + LENGTH_RECHECK_DELAY)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_a_second_start_while_a_check_runs_is_ignored(hass: HomeAssistant, reload: Mock) -> None:
    """Two triggers at once share one check: the pending second read is not orphaned by a restart."""
    clock, client, _rejected, check = make(hass, [90, 90])
    check.start(10)
    await hass.async_block_till_done(wait_background_tasks=True)
    check.start(10)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (client.get_length.await_count, len(clock.calls)) == (1, 1)
    clock.advance_to(clock.now + LENGTH_RECHECK_DELAY)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert client.get_length.await_count == 2
    reload.assert_called_once()


async def test_an_unanswered_read_is_tried_again_after_a_wait(hass: HomeAssistant, reload: Mock) -> None:
    """A controller still starting up gets the whole check again later, and a stop drops the wait."""
    clock, client, _rejected, check = make(hass, [ConnectError("x"), 90, 90, ConnectError("x")])
    await run(hass, clock, check)
    assert client.get_length.await_count == 1
    clock.advance_to(clock.now + LENGTH_RETRY_DELAY)
    await hass.async_block_till_done(wait_background_tasks=True)
    clock.advance_to(clock.now + LENGTH_RECHECK_DELAY)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert client.get_length.await_count == 3
    reload.assert_called_once()

    await run(hass, clock, check)
    assert check.stop() is True
    clock.advance_to(clock.now + LENGTH_RETRY_DELAY)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert client.get_length.await_count == 4


async def test_expected_count_reads_once(hass: HomeAssistant, reload: Mock) -> None:
    clock, client, _rejected, check = make(hass, [10])
    await run(hass, clock, check)
    assert (client.get_length.await_count, clock.calls) == (1, [])
    reload.assert_not_called()


async def test_confirmed_change_reloads_once(hass: HomeAssistant, reload: Mock, caplog: pytest.LogCaptureFixture) -> None:
    """The second read waits LENGTH_RECHECK_DELAY; agreement logs one warning naming the count and reloads."""
    clock, client, _rejected, check = make(hass, [90, 90])
    check.start(10)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (client.get_length.await_count, [h.delay for h in clock.calls]) == (1, [LENGTH_RECHECK_DELAY])

    clock.advance_to(LENGTH_RECHECK_DELAY)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert client.get_length.await_count == 2
    reload.assert_called_once()
    records = [r for r in caplog.records if r.name.endswith("recovery")]
    assert [(r.levelno, "90" in r.getMessage()) for r in records] == [(logging.WARNING, True)]


async def test_unconfirmed_change_does_not_reload(hass: HomeAssistant, reload: Mock) -> None:
    clock, client, _rejected, check = make(hass, [90, 10])
    await run(hass, clock, check)
    assert client.get_length.await_count == 2
    reload.assert_not_called()


async def test_sticky_mismatch_reloads_only_once(hass: HomeAssistant, reload: Mock) -> None:
    """A count that stays wrong across recoveries cannot reload the entry again."""
    clock, client, _rejected, check = make(hass, [90] * 4)
    await run(hass, clock, check)
    await run(hass, clock, check)
    assert client.get_length.await_count == 4
    reload.assert_called_once()


@pytest.mark.parametrize("lengths", [[ConnectError("x")], [90, ConnectError("x")]], ids=["first", "second"])
async def test_unreachable_gives_up_quietly(
    hass: HomeAssistant, reload: Mock, caplog: pytest.LogCaptureFixture, lengths: list[Any]
) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.leafstream.recovery")
    clock, client, rejected, check = make(hass, lengths)
    await run(hass, clock, check)
    assert client.get_length.await_count == len(lengths)
    assert [r.levelno for r in caplog.records if r.name.endswith("recovery")] == [logging.DEBUG]
    reload.assert_not_called()
    rejected.assert_not_awaited()


@pytest.mark.parametrize("lengths", [[AuthError("x")], [90, AuthError("x")]], ids=["first", "second"])
async def test_rejected_token_hands_off(hass: HomeAssistant, reload: Mock, lengths: list[Any]) -> None:
    clock, _client, rejected, check = make(hass, lengths)
    await run(hass, clock, check)
    rejected.assert_awaited_once_with()
    reload.assert_not_called()


async def test_stop_cancels_the_pending_second_read(hass: HomeAssistant, reload: Mock) -> None:
    clock, client, _rejected, check = make(hass, [90, 90])
    check.start(10)
    await hass.async_block_till_done(wait_background_tasks=True)
    check.stop()
    check.stop()
    clock.advance_to(LENGTH_RECHECK_DELAY)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert client.get_length.await_count == 1
    reload.assert_not_called()


@pytest.fixture
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(watcher, "POLL_INTERVAL", 0.02)
    monkeypatch.setattr(recovery, "LENGTH_RECHECK_DELAY", 0.02)
    monkeypatch.setattr(egress, "KEYFRAME_INTERVAL", 60)


async def until(hass: HomeAssistant, done: Callable[[], bool]) -> None:
    """Wait up to 3 s for a condition."""
    for _ in range(300):
        if done():
            break
        await asyncio.sleep(0.01)
    assert done()
    await hass.async_block_till_done(wait_background_tasks=True)


async def recover(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Stream until a failed poll then a scene gives a reboot verdict, then send the frame that re-enables."""
    current = entry.runtime_data.bridge
    await send_ddp(ddp_port(), FRAME)
    await until(hass, lambda: current._recovering)
    await send_ddp(ddp_port(), FRAME)


@pytest.mark.usefixtures("socket_enabled", "fast")
async def test_changed_count_reloads_once_and_the_sticky_count_does_not_loop(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A reboot leaving /length at 90 reloads once; the reloaded entry's own recovery reads 90 and stops."""
    script(aioclient_mock, "/", [ON])
    script(aioclient_mock, "/length", [{"numLEDs": 3}, {"numLEDs": 90}])
    selects: list[Any] = [{"select": ""}, aiohttp.ClientError(), {"select": SCENE}, {"select": ""}]
    script(aioclient_mock, "/effects/select", selects)
    entry = await load(hass, aioclient_mock)
    first = entry.runtime_data.bridge
    reloading = asyncio.Event()
    schedule = hass.config_entries.async_schedule_reload

    def spy(entry_id: str) -> None:
        reloading.set()
        schedule(entry_id)

    with patch.object(hass.config_entries, "async_schedule_reload", side_effect=spy) as reload_spy:
        await recover(hass, entry)
        async with asyncio.timeout(3):
            await reloading.wait()
        await until(hass, lambda: entry.state is ConfigEntryState.LOADED and entry.runtime_data.bridge is not first)
        assert entry.runtime_data.bridge._led_count == 90

        selects[:] = [aiohttp.ClientError(), {"select": SCENE}, {"select": ""}]
        await recover(hass, entry)
        await settle(hass)
        # Setup, two re-check reads, the reload's setup, one read for WLED's 3-LED frames, and the second recovery's.
        assert (reload_spy.call_count, calls(aioclient_mock, "GET", "/length")) == (1, 6)
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.usefixtures("socket_enabled", "fast")
async def test_plain_first_enable_reads_no_length(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Without a reboot verdict, streaming and polling never re-read /length."""
    script(aioclient_mock, "/", [ON])
    played = script(aioclient_mock, "/effects/select", [{"select": ""}] * 3)
    entry = await load(hass, aioclient_mock)
    await send_ddp(ddp_port(), FRAME)
    await played_out(hass, played)
    assert calls(aioclient_mock, "GET", "/length") == 1
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.usefixtures("socket_enabled")
async def test_recheck_cut_short_by_a_release_runs_on_the_next_enable(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, reload: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A release inside the second-read window keeps the re-check owed; the next enable confirms the change once."""
    monkeypatch.setattr(recovery, "LENGTH_RECHECK_DELAY", 0.3)
    script(aioclient_mock, "/length", [{"numLEDs": 3}, {"numLEDs": 90}])
    entry = await load(hass, aioclient_mock)
    b = entry.runtime_data.bridge

    b._on_verdict(Verdict.REENABLE)
    b._on_enabled()
    await until(hass, lambda: calls(aioclient_mock, "GET", "/length") == 2)
    b.set_paused(True)
    b.set_paused(False)
    b._on_enabled()
    await until(hass, lambda: reload.called)
    await asyncio.sleep(0.4)

    assert (reload.call_count, calls(aioclient_mock, "GET", "/length")) == (1, 4)
    assert await hass.config_entries.async_unload(entry.entry_id)
