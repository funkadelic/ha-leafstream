"""Tests for the no-frames Repairs issue."""

import asyncio
import json
from datetime import timedelta
from pathlib import Path
from string import Formatter

import pytest
from homeassistant.const import CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components import leafstream
from custom_components.leafstream.const import CONF_SOURCE_IP, DOMAIN, NO_FRAMES_TIMEOUT
from custom_components.leafstream.issues import REPORT_MODEL_URL

from .conftest import GOLDEN_DDP, LOCAL, add_entry, load_fixture, register_controller, until
from .test_bridge import arrives, load, receiver, send_ddp

pytestmark = pytest.mark.usefixtures("socket_enabled")
__all__ = ["receiver"]


def issue(hass: HomeAssistant, entry: MockConfigEntry) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"no_frames_{entry.entry_id}")


async def silence(hass: HomeAssistant) -> None:
    """Jump past the no-frames window."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=NO_FRAMES_TIMEOUT + 1))
    await hass.async_block_till_done()


async def test_silence_raises_a_warning_and_the_first_frame_clears_it_for_this_load(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """The issue carries the port and the README link; once a frame lands, later silence does not bring it back until a reload."""
    entry = await load(hass, aioclient_mock)
    await silence(hass)
    raised = issue(hass, entry)
    assert raised is not None
    assert (raised.severity, raised.is_fixable, raised.is_persistent) == (ir.IssueSeverity.WARNING, False, False)
    assert raised.learn_more_url is not None
    assert raised.learn_more_url.endswith("ha-leafstream#wled-setup")
    assert raised.translation_key == "no_frames"
    assert raised.translation_placeholders == {"port": str(entry.data[CONF_PORT]), "source_ip": ""}

    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await arrives(receiver)
    assert issue(hass, entry) is None
    await silence(hass)
    assert issue(hass, entry) is None
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_frame_before_the_timeout_means_no_issue(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """A frame inside the window cancels the check."""
    entry = await load(hass, aioclient_mock)
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await arrives(receiver)
    await silence(hass)
    assert issue(hass, entry) is None
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_frame_while_paused_cancels_the_check(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A paused bridge still counts the frame as WLED being set up."""
    entry = await load(hass, aioclient_mock)
    bridge = entry.runtime_data.bridge
    bridge.set_paused(True)
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await until(lambda: bridge._held is not None)
    await silence(hass)
    assert issue(hass, entry) is None
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_filtered_sender_does_not_count(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A packet from an address other than the WLED source IP leaves the check running."""
    entry = await load(hass, aioclient_mock, options={CONF_SOURCE_IP: "192.0.2.99"})
    bridge = entry.runtime_data.bridge
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await until(lambda: bridge.foreign_dropped == 1)
    await silence(hass)
    raised = issue(hass, entry)
    assert raised is not None
    assert raised.translation_key == "no_frames_filtered"
    assert raised.translation_placeholders == {"port": str(entry.data[CONF_PORT]), "source_ip": "192.0.2.99"}
    assert raised.learn_more_url is not None
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert issue(hass, entry) is None


async def test_a_reload_restarts_the_window(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """Frames before a reload do not count for the next load."""
    entry = await load(hass, aioclient_mock)
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await arrives(receiver)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert issue(hass, entry) is None
    await silence(hass)
    assert issue(hass, entry) is not None
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert issue(hass, entry) is None


def test_repair_texts_use_the_placeholders_the_issue_supplies() -> None:
    """NoFramesWatch passes port, plus source_ip when filtering; model_notice passes model. The texts name exactly those."""
    issues = json.loads((Path(leafstream.__file__).parent / "translations" / "en.json").read_text())["issues"]
    names = {key: {f for _, f, _, _ in Formatter().parse(issues[key]["description"]) if f} for key in issues}
    assert names == {
        "no_frames": {"port"},
        "no_frames_filtered": {"port", "source_ip"},
        "untested_model": {"model"},
        "unknown_model": {"model"},
    }


@pytest.mark.parametrize(("model", "key"), [("NL73K3", None), ("NL71K1", "untested_model"), ("NX0000", "unknown_model")])
async def test_untested_or_unknown_model_raises_a_notice_until_unload(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, model: str, key: str | None
) -> None:
    """A model outside the tested set gets a Repairs notice naming it, linked to the report form; unload clears it."""
    register_controller(aioclient_mock, LOCAL, root={**load_fixture("get_root.json"), "model": model}, length={"numLEDs": 10})
    entry = add_entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    found = ir.async_get(hass).async_get_issue(DOMAIN, f"model_{entry.entry_id}")
    if key is None:
        assert found is None
    else:
        assert found is not None
        assert (found.translation_key, found.translation_placeholders) == (key, {"model": model})
        assert found.learn_more_url == REPORT_MODEL_URL
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"model_{entry.entry_id}") is None
