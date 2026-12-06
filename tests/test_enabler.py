"""Tests for the lazy streaming enabler."""

import asyncio
import logging
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse
from yarl import URL

from custom_components.leafstream.client import NanoleafClient
from custom_components.leafstream.const import DOMAIN
from custom_components.leafstream.enabler import StreamEnabler

from .conftest import HOST, TOKEN, base_url, register_controller


class Clock:
    """A settable clock."""

    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def _enabler(hass: HomeAssistant, clock: Clock, on_enabled: Mock, on_rejected: AsyncMock) -> StreamEnabler:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: HOST, CONF_TOKEN: TOKEN})
    entry.add_to_hass(hass)
    client = NanoleafClient(async_get_clientsession(hass), HOST, TOKEN)
    return StreamEnabler(hass, entry, client, on_enabled, on_rejected, clock=clock)


def _puts(aioclient_mock: AiohttpClientMocker) -> int:
    return len([call for call in aioclient_mock.mock_calls if call[0] == "PUT"])


async def test_first_frame_enables_once(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Three quick frames start one PUT; success enables and later frames start none."""
    register_controller(aioclient_mock)
    on_enabled = Mock()
    enabler = _enabler(hass, Clock(), on_enabled, AsyncMock())

    for _ in range(3):
        enabler.on_frame()
    await hass.async_block_till_done(wait_background_tasks=True)

    assert _puts(aioclient_mock) == 1
    assert enabler.enabled
    on_enabled.assert_called_once_with()

    enabler.on_frame()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _puts(aioclient_mock) == 1


def _script(aioclient_mock: AiohttpClientMocker, outcomes: list[int | Exception], gate: asyncio.Event | None = None) -> None:
    """Answer successive PUT /effects calls from outcomes (a status or an exception to raise)."""

    async def answer(method: str, url: URL, data: object) -> AiohttpClientMockResponse:
        if gate is not None:
            await gate.wait()
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return AiohttpClientMockResponse(method, url, status=outcome)

    aioclient_mock.put(f"{base_url()}/effects", side_effect=answer)


async def _frame(hass: HomeAssistant, enabler: StreamEnabler) -> None:
    enabler.on_frame()
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_failed_put_waits_for_cooldown(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    """A failed PUT backs off 5 s then 10 s, logs once per streak, and recovery logs one info line."""
    _script(aioclient_mock, [500, 500, 204])
    clock = Clock()
    on_enabled = Mock()
    enabler = _enabler(hass, clock, on_enabled, AsyncMock())
    caplog.set_level(logging.DEBUG, logger="custom_components.leafstream.enabler")

    await _frame(hass, enabler)
    assert _puts(aioclient_mock) == 1
    assert not enabler.enabled
    on_enabled.assert_not_called()
    assert [r.levelno for r in caplog.records] == [logging.WARNING]

    clock.now += 1
    await _frame(hass, enabler)
    assert _puts(aioclient_mock) == 1

    clock.now += 4
    await _frame(hass, enabler)
    assert _puts(aioclient_mock) == 2
    assert [r.levelno for r in caplog.records] == [logging.WARNING, logging.DEBUG]

    clock.now += 9
    await _frame(hass, enabler)
    assert _puts(aioclient_mock) == 2

    clock.now += 1
    await _frame(hass, enabler)
    assert _puts(aioclient_mock) == 3
    assert enabler.enabled
    on_enabled.assert_called_once_with()
    assert [r.levelno for r in caplog.records] == [logging.WARNING, logging.DEBUG, logging.INFO]


async def test_one_request_in_flight(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Frames during an unanswered PUT start no second request."""
    gate = asyncio.Event()
    _script(aioclient_mock, [204], gate)
    enabler = _enabler(hass, Clock(), Mock(), AsyncMock())

    enabler.on_frame()
    await asyncio.sleep(0)
    enabler.on_frame()
    enabler.on_frame()
    gate.set()
    await hass.async_block_till_done(wait_background_tasks=True)

    assert _puts(aioclient_mock) == 1
    assert enabler.enabled


async def test_timeout_behaves_like_server_error(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A timed-out PUT leaves streaming off and waits out the cooldown."""
    _script(aioclient_mock, [TimeoutError(), 204])
    clock = Clock()
    enabler = _enabler(hass, clock, Mock(), AsyncMock())

    await _frame(hass, enabler)
    assert not enabler.enabled
    await _frame(hass, enabler)
    assert _puts(aioclient_mock) == 1

    clock.now += 5
    await _frame(hass, enabler)
    assert enabler.enabled


async def test_auth_rejection_hands_off_once(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    """A 401 awaits on_rejected once and no later frame sends; logging and the reload are the bridge's job."""
    caplog.set_level(logging.DEBUG, logger="custom_components.leafstream.enabler")
    _script(aioclient_mock, [401])
    clock = Clock()
    on_rejected = AsyncMock()
    enabler = _enabler(hass, clock, Mock(), on_rejected)

    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        await _frame(hass, enabler)
        clock.now += 5
        await _frame(hass, enabler)

    assert _puts(aioclient_mock) == 1
    on_rejected.assert_awaited_once_with()
    reload.assert_not_called()
    assert not enabler.enabled
    assert [r for r in caplog.records if r.name == "custom_components.leafstream.enabler"] == []


async def test_backoff_doubles_to_the_cap(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Retries start exactly at 5, 10, 20, 40, 60 and 60 s after each failure, and not a tick earlier."""
    _script(aioclient_mock, [500] * 7)
    clock = Clock()
    enabler = _enabler(hass, clock, Mock(), AsyncMock())

    for puts, at in enumerate([100, 105, 115, 135, 175, 235, 295], start=1):
        if puts > 1:
            clock.now = at - 0.001
            await _frame(hass, enabler)
            assert _puts(aioclient_mock) == puts - 1
        clock.now = at
        await _frame(hass, enabler)
        assert _puts(aioclient_mock) == puts


async def test_backoff_restarts_at_five_seconds_after_success_and_reset(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Success, and a backoff-forgetting reset, each put the next failure back on the 5 s delay."""
    _script(aioclient_mock, [500, 500, 204, 500, 500, 500, 500])
    clock = Clock()
    enabler = _enabler(hass, clock, Mock(), AsyncMock())

    await _frame(hass, enabler)
    clock.now += 5
    await _frame(hass, enabler)
    clock.now += 10
    await _frame(hass, enabler)
    assert enabler.enabled

    enabler.enabled = False
    await _frame(hass, enabler)
    clock.now += 4.999
    await _frame(hass, enabler)
    assert _puts(aioclient_mock) == 4
    clock.now += 0.001
    await _frame(hass, enabler)
    assert _puts(aioclient_mock) == 5

    enabler.reset(forget_backoff=True)
    await _frame(hass, enabler)
    clock.now += 5
    await _frame(hass, enabler)
    assert _puts(aioclient_mock) == 7


async def test_plain_reset_keeps_the_backoff(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A release mid-outage neither retries early nor shortens the next delay."""
    _script(aioclient_mock, [500, 500, 500])
    clock = Clock()
    enabler = _enabler(hass, clock, Mock(), AsyncMock())

    await _frame(hass, enabler)
    enabler.reset()
    clock.now += 4.999
    await _frame(hass, enabler)
    assert _puts(aioclient_mock) == 1
    clock.now += 0.001
    await _frame(hass, enabler)
    enabler.reset()
    clock.now += 9.999
    await _frame(hass, enabler)
    assert _puts(aioclient_mock) == 2
    clock.now += 0.001
    await _frame(hass, enabler)
    assert _puts(aioclient_mock) == 3


async def test_reset_cancels_an_inflight_put(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A reset mid-PUT means that PUT never enables; the next frame starts a fresh one at once."""
    gate = asyncio.Event()
    _script(aioclient_mock, [204, 204], gate)
    on_enabled = Mock()
    enabler = _enabler(hass, Clock(), on_enabled, AsyncMock())

    enabler.on_frame()
    await asyncio.sleep(0)
    enabler.reset()
    gate.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    on_enabled.assert_not_called()
    assert not enabler.enabled

    await _frame(hass, enabler)
    assert (_puts(aioclient_mock), enabler.enabled) == (2, True)
    on_enabled.assert_called_once_with()


async def test_failures_count_failed_puts_only(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Each failed PUT adds one; a success adds none."""
    _script(aioclient_mock, [500, 500, 204])
    clock = Clock()
    enabler = _enabler(hass, clock, Mock(), AsyncMock())
    assert enabler.failures == 0

    await _frame(hass, enabler)
    assert enabler.failures == 1
    clock.now += 5
    await _frame(hass, enabler)
    assert enabler.failures == 2
    clock.now += 10
    await _frame(hass, enabler)
    assert (enabler.enabled, enabler.failures) == (True, 2)


async def test_a_rejected_token_is_not_a_failure(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A 401 is handed to on_rejected and does not count as a failed PUT."""
    _script(aioclient_mock, [401])
    enabler = _enabler(hass, Clock(), Mock(), AsyncMock())

    await _frame(hass, enabler)
    assert enabler.failures == 0
