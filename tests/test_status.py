"""Tests for the availability state machine, the idle probe, and the entities that follow them."""

import asyncio
import logging
from collections.abc import Callable
from unittest.mock import AsyncMock, Mock, patch

import aiohttp
import pytest
from homeassistant.const import CONF_PORT, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse
from yarl import URL

from custom_components.leafstream import status, watcher
from custom_components.leafstream.client import AuthError, ConnectError
from custom_components.leafstream.const import DOMAIN
from custom_components.leafstream.status import MISS_THRESHOLD, PROBE_INTERVAL, Status

from .conftest import GOLDEN_DDP, LOCAL, SERIAL, TOKEN, base_url, calls, register_controller
from .test_bridge import load, receiver, send_ddp
from .test_pacer import FakeClock
from .test_watcher import ON, script

INFO = "custom_components.leafstream.status"
__all__ = ["receiver"]


def make(hass: HomeAssistant) -> tuple[FakeClock, AsyncMock, AsyncMock, Mock, Status]:
    """A status on a fake clock with a listener registered."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    client, on_rejected, listener, clock = AsyncMock(), AsyncMock(), Mock(), FakeClock()
    sts = Status(hass, entry, client, on_rejected, clock=clock)
    sts.add_listener(listener)
    return clock, client, on_rejected, listener, sts


def info_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == INFO and r.levelno == logging.INFO]


def test_misses_flip_on_the_third_and_log_once_each_way(hass: HomeAssistant, caplog: pytest.LogCaptureFixture) -> None:
    """Two misses do nothing; the third flips once; more misses and a success flip back once."""
    caplog.set_level(logging.INFO)
    _, _, _, listener, sts = make(hass)
    for _ in range(MISS_THRESHOLD - 1):
        sts.miss()
    assert (sts.available, listener.call_count, info_lines(caplog)) == (True, 0, [])

    sts.miss()
    sts.miss()
    assert (sts.available, listener.call_count, info_lines(caplog)) == (False, 1, ["Nanoleaf controller is unreachable"])

    sts.ok()
    sts.ok()
    assert (sts.available, listener.call_count) == (True, 2)
    assert info_lines(caplog)[1:] == ["Nanoleaf controller is reachable again"]


def test_a_raising_listener_does_not_stop_the_others(hass: HomeAssistant, caplog: pytest.LogCaptureFixture) -> None:
    """The failure is logged by type only, and later listeners still run."""
    _, _, _, listener, sts = make(hass)
    sts.add_listener(Mock(side_effect=ValueError(TOKEN)))
    for _ in range(MISS_THRESHOLD):
        sts.miss()
    assert (sts.available, listener.call_count) == (False, 1)
    assert "A status listener raised ValueError" in caplog.text
    assert TOKEN not in caplog.text


def test_a_success_resets_the_miss_count(hass: HomeAssistant, caplog: pytest.LogCaptureFixture) -> None:
    """Miss, miss, success, miss, miss stays available and logs nothing."""
    caplog.set_level(logging.INFO)
    _, _, _, listener, sts = make(hass)
    for step in (sts.miss, sts.miss, sts.ok, sts.miss, sts.miss):
        step()
    assert (sts.available, listener.call_count, info_lines(caplog)) == (True, 0, [])


async def probe_tick(hass: HomeAssistant, clock: FakeClock) -> None:
    clock.advance_to(clock.now + PROBE_INTERVAL)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_a_recent_success_skips_the_read(hass: HomeAssistant) -> None:
    """The tick under PROBE_INTERVAL from the last success reads nothing and schedules the next."""
    clock, client, _, _, sts = make(hass)
    sts.start()
    clock.now = 10
    sts.ok()
    clock.advance_to(PROBE_INTERVAL)  # the first tick lands 20 after the success
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (client.get_state.await_count, len(clock.calls)) == (0, 2)
    await probe_tick(hass, clock)  # 60: 50 after the success
    assert (client.get_state.await_count, len(clock.calls)) == (1, 3)


async def test_the_probe_reads_once_and_counts_the_outcome(hass: HomeAssistant) -> None:
    """A failed read is a miss, a good one resets; either way the next tick is scheduled."""
    clock, client, _, listener, sts = make(hass)
    client.get_state.side_effect = [ConnectError("x")] * MISS_THRESHOLD + [(True, "effect")]
    sts.start()
    for _ in range(MISS_THRESHOLD):
        await probe_tick(hass, clock)
    assert (sts.available, client.get_state.await_count, len(clock.calls)) == (False, MISS_THRESHOLD, MISS_THRESHOLD + 1)
    await probe_tick(hass, clock)
    assert (sts.available, listener.call_count, len(clock.calls)) == (True, 2, MISS_THRESHOLD + 2)


async def test_a_rejected_probe_hands_off_without_rescheduling(hass: HomeAssistant) -> None:
    """A 401 awaits on_rejected once and leaves no next tick."""
    clock, client, on_rejected, _, sts = make(hass)
    client.get_state.side_effect = AuthError("x")
    sts.start()
    await probe_tick(hass, clock)
    on_rejected.assert_awaited_once_with()
    assert len(clock.calls) == 1


async def test_start_twice_and_stop_cancel_everything(hass: HomeAssistant) -> None:
    """A second start adds no tick; stop cancels a pending tick and a probe in flight."""
    gate = asyncio.Event()

    async def blocked() -> tuple[bool, str]:
        await gate.wait()
        return True, "effect"

    clock, client, _, listener, sts = make(hass)
    client.get_state.side_effect = blocked
    sts.start()
    sts.start()
    assert len(clock.calls) == 1
    clock.advance_to(PROBE_INTERVAL)
    await asyncio.sleep(0)
    sts.start()  # a probe is in flight
    assert len(clock.calls) == 1
    sts.stop()
    gate.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(clock.calls) == 1

    sts.start()
    sts.stop()
    assert clock.calls[-1].cancelled
    sts.stop()
    assert listener.call_count == 0


def entity_ids(hass: HomeAssistant) -> dict[str, str]:
    registry = er.async_get(hass)
    wanted = {
        "streaming": "binary_sensor",
        "frames_per_second": "sensor",
        "last_frame": "sensor",
        "error_count": "sensor",
        "paused": "switch",
    }
    ids = {key: registry.async_get_entity_id(domain, DOMAIN, f"{SERIAL}_{key}") for key, domain in wanted.items()}
    assert None not in ids.values()
    return {key: value for key, value in ids.items() if value}


async def state_of(hass: HomeAssistant, entity_id: str, wanted: str) -> None:
    await until(lambda: hass.states.get(entity_id).state == wanted)
    assert hass.states.get(entity_id).state == wanted


async def state_not(hass: HomeAssistant, entity_id: str, unwanted: str) -> None:
    await until(lambda: hass.states.get(entity_id).state != unwanted)


async def until(condition: Callable[[], object]) -> None:
    for _ in range(300):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the condition never held")


@pytest.mark.usefixtures("socket_enabled")
async def test_an_unreachable_idle_controller_turns_status_entities_unavailable_but_not_paused(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Three failed probes make the status entities unavailable while Paused still works; one good read restores them."""
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(status, "PROBE_INTERVAL", 0.05)
    entry = await load(hass, aioclient_mock)
    ids = entity_ids(hass)
    gone = [ids[key] for key in ("streaming", "frames_per_second", "last_frame", "error_count")]
    assert hass.states.get(ids["streaming"]).state == STATE_OFF

    aioclient_mock.clear_requests()
    script(aioclient_mock, "/", [aiohttp.ClientError()])
    for entity_id in gone:
        await state_of(hass, entity_id, STATE_UNAVAILABLE)
    assert hass.states.get(ids["paused"]).state != STATE_UNAVAILABLE
    for service, wanted in (("turn_on", STATE_ON), ("turn_off", STATE_OFF)):
        await hass.services.async_call("switch", service, {"entity_id": ids["paused"]}, blocking=True)
        assert hass.states.get(ids["paused"]).state == wanted
    assert info_lines(caplog) == ["Nanoleaf controller is unreachable"]

    aioclient_mock.clear_requests()
    register_controller(aioclient_mock, LOCAL, root=ON)
    for entity_id in gone:
        await state_not(hass, entity_id, STATE_UNAVAILABLE)
    assert info_lines(caplog) == ["Nanoleaf controller is unreachable", "Nanoleaf controller is reachable again"]
    assert calls(aioclient_mock, "PUT") == 0
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.usefixtures("socket_enabled")
async def test_watcher_polls_drive_the_same_availability(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    receiver: asyncio.Queue[bytes],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """While streaming, failed polls flip the entities unavailable and a good poll flips them back, one line each way."""
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(watcher, "POLL_INTERVAL", 0.02)
    entry = await load(hass, aioclient_mock)
    ids = entity_ids(hass)
    down = [False]

    async def answer(method: str, url: URL, data: object) -> AiohttpClientMockResponse:
        if down[0]:
            raise aiohttp.ClientError()
        return AiohttpClientMockResponse(method, url, json=ON)

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{base_url(LOCAL)}/", side_effect=answer)
    aioclient_mock.get(f"{base_url(LOCAL)}/effects/select", json={"select": ""})
    register_controller(aioclient_mock, LOCAL, root=ON)
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await state_of(hass, ids["streaming"], STATE_ON)

    down[0] = True
    await state_of(hass, ids["error_count"], STATE_UNAVAILABLE)
    assert info_lines(caplog) == ["Nanoleaf controller is unreachable"]
    down[0] = False
    await state_not(hass, ids["error_count"], STATE_UNAVAILABLE)
    assert info_lines(caplog)[1:] == ["Nanoleaf controller is reachable again"]
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.usefixtures("socket_enabled")
async def test_a_rejected_probe_reloads_once(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A probe answered 401 stops the bridge and schedules one reload, and probes no more."""
    monkeypatch.setattr(status, "PROBE_INTERVAL", 0.05)
    entry = await load(hass, aioclient_mock)
    aioclient_mock.clear_requests()
    register_controller(aioclient_mock, LOCAL, root_status=401)
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        await until(lambda: reload.call_count)
        await asyncio.sleep(0.2)
    reload.assert_called_once_with(entry.entry_id)
    assert calls(aioclient_mock, "GET", "/") == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
