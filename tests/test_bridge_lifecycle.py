"""Bridge stop, rejection and backoff across releases."""

import asyncio
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse
from yarl import URL

from custom_components.leafstream import watcher

from .conftest import GOLDEN_DDP, LOCAL, base_url, calls
from .test_bridge import arrives, load, receiver

__all__ = ["receiver"]

pytestmark = pytest.mark.usefixtures("socket_enabled")

ADDR = (LOCAL, 4048)


def gated_put(aioclient_mock: AiohttpClientMocker, status: int) -> tuple[asyncio.Event, asyncio.Event]:
    """PUT /effects waits for the second event, then answers status; the first is set once it starts."""
    started, release = asyncio.Event(), asyncio.Event()

    async def answer(method: str, url: URL, data: object) -> AiohttpClientMockResponse:
        started.set()
        await release.wait()
        return AiohttpClientMockResponse(method, url, status=status)

    aioclient_mock.put(f"{base_url(LOCAL)}/effects", side_effect=answer)
    return started, release


async def test_put_answered_after_stop_starts_nothing(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A display PUT that succeeds after the bridge stopped neither sends nor polls."""
    monkeypatch.setattr(watcher, "POLL_INTERVAL", 0.02)
    started, release = gated_put(aioclient_mock, 204)
    entry = await load(hass, aioclient_mock)
    b = entry.runtime_data.bridge

    b._on_datagram(GOLDEN_DDP, ADDR)
    async with asyncio.timeout(2):
        await started.wait()
    await b.async_stop()
    release.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    await asyncio.sleep(0.1)

    assert calls(aioclient_mock, "GET", "/") == 1  # setup only
    with pytest.raises(TimeoutError):
        await arrives(receiver, 0.1)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_pause_during_the_rejection_hand_off_reloads(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A 401 on the display PUT reloads once even when a pause lands while the bridge is closing."""
    _started, release = gated_put(aioclient_mock, 401)
    entry = await load(hass, aioclient_mock)
    b = entry.runtime_data.bridge
    assert b._listener is not None
    closing, close_gate = asyncio.Event(), asyncio.Event()
    close = b._listener.close

    async def slow_close() -> None:
        closing.set()
        await close_gate.wait()
        await close()

    with (
        patch.object(b._listener, "close", side_effect=slow_close),
        patch.object(hass.config_entries, "async_schedule_reload") as reload,
    ):
        b._on_datagram(GOLDEN_DDP, ADDR)
        release.set()
        async with asyncio.timeout(2):
            await closing.wait()
        b.set_paused(True)
        close_gate.set()
        await hass.async_block_till_done(wait_background_tasks=True)

    reload.assert_called_once_with(entry.entry_id)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_backoff_survives_an_idle_release_until_a_resume(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A failing controller is not re-tried on the next WLED burst after an idle; a resume from pause retries at once."""
    aioclient_mock.put(f"{base_url(LOCAL)}/effects", status=500)
    entry = await load(hass, aioclient_mock)
    b = entry.runtime_data.bridge

    b._on_datagram(GOLDEN_DDP, ADDR)
    await hass.async_block_till_done(wait_background_tasks=True)
    b._on_idle()
    b._on_datagram(GOLDEN_DDP, ADDR)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls(aioclient_mock, "PUT", "/effects") == 1

    b.set_paused(True)
    b._on_datagram(GOLDEN_DDP, ADDR)
    b.set_paused(False)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls(aioclient_mock, "PUT", "/effects") == 2
    assert await hass.config_entries.async_unload(entry.entry_id)
