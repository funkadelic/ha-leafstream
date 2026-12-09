"""Seeded random event sequences against a live bridge, checking its state rules after every step."""

import asyncio
import random
from collections.abc import Callable

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse
from yarl import URL

from custom_components.leafstream import recovery
from custom_components.leafstream.bridge import Bridge, Mode
from custom_components.leafstream.watcher import Verdict

from .conftest import GOLDEN_DDP, LOCAL, SERIAL, base_url
from .test_bridge import load

pytestmark = pytest.mark.usefixtures("socket_enabled")

ADDR = (LOCAL, 4048)
STEPS = 1500


def assert_invariants(b: Bridge) -> None:
    """The rules in the Bridge docstring, which hold until the bridge stops."""
    assert b._held is None or (b.mode is Mode.PAUSED and b.receiving)
    assert not b.streaming or b.mode is Mode.LIVE
    assert not (b._recovering and b.streaming)
    assert b.pause_set or b.mode is Mode.PAUSED


def gate_requests(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, rng: random.Random) -> list[asyncio.Future[None]]:
    """Display PUTs and LED count reads wait until the test answers them; a count read sees 3 or 4 LEDs."""
    pending: list[asyncio.Future[None]] = []

    async def answer(method: str, url: URL, _data: object) -> AiohttpClientMockResponse:
        future = hass.loop.create_future()
        pending.append(future)
        await future
        if method == "GET":
            return AiohttpClientMockResponse(method, url, json={"numLEDs": rng.choice((3, 4))})
        return AiohttpClientMockResponse(method, url, status=204)

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{base_url(LOCAL)}/", json={"model": "NL73K3", "serialNo": SERIAL, "name": "Test"})
    aioclient_mock.get(f"{base_url(LOCAL)}/length", side_effect=answer)
    aioclient_mock.put(f"{base_url(LOCAL)}/effects", side_effect=answer)
    return pending


@pytest.mark.parametrize("seed", range(4))
async def test_random_events_keep_the_rules(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch, seed: int
) -> None:
    """Frames, pause toggles, idles, verdicts, count re-reads and late answers in any order never break the rules."""
    monkeypatch.setattr(recovery, "LENGTH_RECHECK_DELAY", 3600)  # a second read never lands mid-run
    entry = await load(hass, aioclient_mock)
    b = entry.runtime_data.bridge
    rng = random.Random(seed)
    pending = gate_requests(hass, aioclient_mock, rng)

    def rechecking() -> bool:
        return b._recheck._slot.running or b._recheck._handle is not None

    def release(handler: Callable[[], None]) -> None:
        """Any release that cuts a re-read short leaves the next enable to re-run it."""
        cut = rechecking()
        handler()
        assert b._recovering or not cut
        assert not rechecking()

    def pause() -> None:
        release(lambda: b.set_paused(True))
        assert b.mode is Mode.PAUSED and not b.streaming

    def resume() -> None:
        before = b.mode
        b.set_paused(False)
        assert b.mode is (Mode.LIVE if before is Mode.PAUSED else before)

    def idle() -> None:
        release(b._on_idle)
        assert not b.receiving and b._held is None and not b._count_checked
        assert b.mode is not Mode.YIELDED

    def verdict() -> None:
        before, v = b.mode, rng.choice((Verdict.YIELD, Verdict.REENABLE))
        release(lambda: b._on_verdict(v))
        expected = Mode.YIELDED if v is Verdict.YIELD else Mode.LIVE
        assert b.mode is (Mode.PAUSED if before is Mode.PAUSED else expected)
        assert not b.streaming and (b._recovering or v is Verdict.YIELD)

    def mismatch() -> None:
        before, checked = b.mode, b._count_checked
        b._on_count_mismatch()
        assert b._count_checked is (checked or before is Mode.LIVE)

    def unanswered() -> None:
        b._on_recheck_unanswered()
        assert not b._count_checked

    events: list[Callable[[], None]] = [
        lambda: b._on_datagram(GOLDEN_DDP, ADDR),
        pause,
        resume,
        idle,
        verdict,
        mismatch,
        unanswered,
    ]
    seen: set[str] = set()
    for _ in range(STEPS):
        waiting = [f for f in pending if not f.done()]
        if waiting and rng.random() < 0.2:
            rng.choice(waiting).set_result(None)
            await asyncio.sleep(0)  # the request returns and its callback runs
            await asyncio.sleep(0)
        else:
            rng.choice(events)()
        assert_invariants(b)
        seen |= {
            name
            for name, hit in (
                ("streaming", b.streaming),
                ("held", b._held is not None),
                ("yielded", b.mode is Mode.YIELDED),
                ("recovering", b._recovering),
                ("put in flight", b._enabler._slot.running),
                ("re-read in flight", b._recheck._slot.running),
            )
            if hit
        }
    assert seen == {"streaming", "held", "yielded", "recovering", "put in flight", "re-read in flight"}
    assert await hass.config_entries.async_unload(entry.entry_id)
