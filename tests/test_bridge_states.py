"""Seeded random event sequences against a live bridge, checking its state invariants after every step."""

import random

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.bridge import Bridge, Mode
from custom_components.leafstream.watcher import Verdict

from .conftest import GOLDEN_DDP, LOCAL
from .test_bridge import load

pytestmark = pytest.mark.usefixtures("socket_enabled")

ADDR = (LOCAL, 4048)
STEPS = 1500


def assert_invariants(b: Bridge) -> None:
    """The rules in the Bridge docstring, which hold until the token is rejected."""
    assert b._held is None or (b.mode is Mode.PAUSED and b.receiving)
    assert not b.streaming or b.mode is Mode.LIVE
    assert not (b._recovering and b.streaming)
    assert b.pause_set or b.mode is Mode.PAUSED


@pytest.mark.parametrize("seed", range(4))
async def test_random_events_keep_the_invariants(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, seed: int) -> None:
    """Frames, pause toggles, idles, verdicts and count re-reads in any order never break the rules."""
    entry = await load(hass, aioclient_mock)
    b = entry.runtime_data.bridge
    rng = random.Random(seed)
    events = [
        lambda: b._on_datagram(GOLDEN_DDP, ADDR),
        lambda: b.set_paused(True),
        lambda: b.set_paused(False),
        b._on_idle,
        lambda: b._on_verdict(rng.choice(list(Verdict))),
        b._on_count_mismatch,
        b._on_recheck_unanswered,
    ]
    seen = set()
    for _ in range(STEPS):
        if rng.random() < 0.15:
            await hass.async_block_till_done()  # lets a display PUT answer and call back
        else:
            rng.choice(events)()
        assert_invariants(b)
        seen.add((b.mode, b.streaming, b._recovering, b._held is not None))
    assert (Mode.LIVE, True, False, False) in seen  # the run reached streaming, so the rules were tested there
    assert await hass.config_entries.async_unload(entry.entry_id)
