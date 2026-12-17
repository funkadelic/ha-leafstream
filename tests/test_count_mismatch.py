"""Tests for re-reading the LED count when WLED sends a different one."""

from collections.abc import Iterator
from unittest.mock import Mock, patch

import aiohttp
import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream import recovery
from custom_components.leafstream.bridge import Mode
from custom_components.leafstream.const import CONF_LED_OFFSET

from .conftest import calls, ddp_port
from .test_bridge import BLUE, GREEN, RED, ddp, load, send_ddp
from .test_switch import settle
from .test_watcher import script

SIX = ddp(RED, GREEN, BLUE, RED, GREEN, BLUE)

pytestmark = pytest.mark.usefixtures("socket_enabled")


@pytest.fixture(autouse=True)
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recovery, "LENGTH_RECHECK_DELAY", 0.02)


@pytest.fixture
def reload(hass: HomeAssistant) -> Iterator[Mock]:
    with patch.object(hass.config_entries, "async_schedule_reload") as mock:
        yield mock


async def test_lights_added_since_setup_reload_the_entry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, reload: Mock
) -> None:
    """WLED sending more LEDs than were counted at setup re-reads /length, and a new count reloads."""
    script(aioclient_mock, "/length", [{"numLEDs": 3}, {"numLEDs": 6}])
    entry = await load(hass, aioclient_mock)

    await send_ddp(ddp_port(), SIX)
    await settle(hass)

    reload.assert_called_once_with(entry.entry_id)
    assert calls(aioclient_mock, "GET", "/length") == 3
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_true_mismatch_reads_once_and_keeps_the_entry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, reload: Mock, caplog: pytest.LogCaptureFixture
) -> None:
    """When the controller still has its count, one re-read confirms it and the warning names WLED's fix."""
    entry = await load(hass, aioclient_mock)

    for _ in range(2):
        await send_ddp(ddp_port(), SIX)
        await settle(hass)

    reload.assert_not_called()
    assert calls(aioclient_mock, "GET", "/length") == 2
    assert "set WLED's LED count to 3" in caplog.text
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_the_count_is_re_read_once_per_wled_session(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, reload: Mock
) -> None:
    """Mismatched frames re-read once; after WLED idles, the next session re-reads again."""
    entry = await load(hass, aioclient_mock)
    for _ in range(2):
        await send_ddp(ddp_port(), SIX)
        await settle(hass)
    assert calls(aioclient_mock, "GET", "/length") == 2

    entry.runtime_data.bridge._on_idle()
    await send_ddp(ddp_port(), SIX)
    await settle(hass)

    assert calls(aioclient_mock, "GET", "/length") == 3
    reload.assert_not_called()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_failed_re_read_is_not_retried_until_wled_idles(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, reload: Mock
) -> None:
    """An unanswered re-read is not tried again on later mismatched frames; after WLED idles it is, as a cut-short check too."""
    script(aioclient_mock, "/length", [{"numLEDs": 3}, aiohttp.ClientError(), {"numLEDs": 3}, {"numLEDs": 3}])
    entry = await load(hass, aioclient_mock)
    for _ in range(3):
        await send_ddp(ddp_port(), SIX)
        await settle(hass)
    assert calls(aioclient_mock, "GET", "/length") == 2

    entry.runtime_data.bridge._on_idle()
    await send_ddp(ddp_port(), SIX)
    await settle(hass)

    assert calls(aioclient_mock, "GET", "/length") == 4  # the mismatch, and the enable after a check cut short
    reload.assert_not_called()
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("state", ["paused", "yielded"])
async def test_a_paused_or_handed_off_bridge_leaves_the_controller_alone(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, reload: Mock, state: str
) -> None:
    """Mismatched frames start no re-read while paused or after a scene pick."""
    entry = await load(hass, aioclient_mock)
    bridge = entry.runtime_data.bridge
    if state == "paused":
        bridge.set_paused(True)
    else:
        bridge.mode = Mode.YIELDED
    await send_ddp(ddp_port(), SIX)
    await settle(hass)

    assert calls(aioclient_mock, "GET", "/length") == 1
    reload.assert_not_called()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_an_offset_entry_re_reads_on_a_longer_frame_and_names_its_range(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, reload: Mock, caplog: pytest.LogCaptureFixture
) -> None:
    """A range ending at LED 4 judges frames against 4: longer re-reads once, shorter warns padded."""
    entry = await load(hass, aioclient_mock, options={CONF_LED_OFFSET: 1})

    await send_ddp(ddp_port(), SIX)
    await settle(hass)
    assert calls(aioclient_mock, "GET", "/length") == 2
    assert "WLED sends 6 LEDs but this controller's range needs 4: the difference is clipped" in caplog.text

    await send_ddp(ddp_port(), ddp(RED, GREEN))
    await settle(hass)
    assert "WLED sends 2 LEDs but this controller's range needs 4: the difference is padded with black" in caplog.text
    assert calls(aioclient_mock, "GET", "/length") == 2
    reload.assert_not_called()
    assert await hass.config_entries.async_unload(entry.entry_id)
