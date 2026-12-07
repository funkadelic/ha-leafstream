"""Tests for the bridge's error counts and pause handling, and the status listener remover."""

from unittest.mock import Mock, patch

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream import bridge as bridge_module
from custom_components.leafstream.bridge import Mode
from custom_components.leafstream.watcher import Verdict

from .conftest import GOLDEN_DDP, LOCAL, calls
from .test_bridge import load
from .test_status import make

pytestmark = pytest.mark.usefixtures("socket_enabled")


async def test_error_counts_report_the_listener_and_sender_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Socket errors on each endpoint show under their own key."""
    entry = await load(hass, aioclient_mock)
    bridge = entry.runtime_data.bridge
    for _ in range(2):
        bridge._listener._protocol.error_received(OSError("listener"))
    for _ in range(3):
        bridge._egress.endpoint._protocol.error_received(OSError("sender"))

    counts = bridge.error_counts()
    assert (counts["udp_listener"], counts["udp_sender"]) == (2, 3)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_pausing_leaves_the_bridge_not_yielded(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A pause clears a yield rather than setting one."""
    entry = await load(hass, aioclient_mock)
    bridge = entry.runtime_data.bridge
    bridge.mode = Mode.YIELDED  # a yield the pause must clear
    bridge.set_paused(True)
    assert bridge.mode is Mode.PAUSED
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("verdict", [Verdict.YIELD, Verdict.REENABLE])
async def test_a_late_verdict_does_not_unpause(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, verdict: Verdict
) -> None:
    """A watcher verdict landing after a pause leaves the bridge paused."""
    entry = await load(hass, aioclient_mock)
    bridge = entry.runtime_data.bridge
    bridge.set_paused(True)
    bridge._on_verdict(verdict)
    assert bridge.mode is Mode.PAUSED
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_frame_held_exactly_the_max_age_is_dropped_on_resume(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """At the age limit the held frame is stale: resuming sends no display PUT."""
    entry = await load(hass, aioclient_mock)
    bridge = entry.runtime_data.bridge
    now = [100.0]
    bridge.set_paused(True)
    with patch.object(bridge, "_loop", Mock(time=lambda: now[0])):
        bridge._on_datagram(GOLDEN_DDP, (LOCAL, 4048))
        now[0] += bridge_module.HELD_MAX_AGE
        bridge.set_paused(False)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls(aioclient_mock, "PUT", "/effects") == 0
    assert await hass.config_entries.async_unload(entry.entry_id)


def test_a_removed_listener_is_no_longer_notified(hass: HomeAssistant) -> None:
    """The remover add_listener returns stops that listener only."""
    _, _, _, kept, sts = make(hass)
    dropped = Mock()
    remove = sts.add_listener(dropped)
    remove()
    sts.notify()
    kept.assert_called_once_with()
    dropped.assert_not_called()
