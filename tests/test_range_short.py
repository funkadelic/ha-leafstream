"""End to end: frames short of an entry's range raise a Repairs issue, a full frame clears it."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import CONF_LED_OFFSET, DOMAIN, SHORT_FRAMES_TIMEOUT
from custom_components.leafstream.ddp import DdpAssembler
from custom_components.leafstream.issues import README_WLED_URL, ShortFrameWatch, async_call_later

from .conftest import ddp_port, until
from .test_bridge import RED, ddp, load, receiver, send_ddp
from .test_ddp import pkt
from .test_ddp_range import leds

pytestmark = pytest.mark.usefixtures("socket_enabled")
__all__ = ["receiver"]


def short_issue(hass: HomeAssistant, entry: MockConfigEntry) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"range_short_{entry.entry_id}")


async def window(hass: HomeAssistant) -> None:
    """Jump past the short-frame window."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=SHORT_FRAMES_TIMEOUT + 1))
    await hass.async_block_till_done()


async def test_short_frames_raise_the_issue_and_a_full_frame_clears_it(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: object
) -> None:
    """A 4-LED feed to a range ending at 5 shows the partial text with the numbers, then clears."""
    entry = await load(hass, aioclient_mock, options={CONF_LED_OFFSET: 2})
    await send_ddp(ddp_port(), ddp(*[RED] * 4))
    await until(lambda: entry.runtime_data.bridge.short_frames.wled_leds == 4)
    await window(hass)
    found = short_issue(hass, entry)
    assert found is not None
    assert found.translation_key == "range_short_partial"
    assert found.translation_placeholders == {
        "name": entry.title,
        "wled_leds": "4",
        "range_end": "5",
        "offset": "2",
        "missing": "1",
    }
    assert (found.learn_more_url, found.is_persistent) == (README_WLED_URL, False)
    await send_ddp(ddp_port(), ddp(*[RED] * 5))
    await until(lambda: short_issue(hass, entry) is None)
    assert await hass.config_entries.async_unload(entry.entry_id)


class Rig:
    """A watch for a range of LEDs 2 to 4 (end 5), fed through a real assembler."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.entry = MockConfigEntry(domain=DOMAIN, title="Porch")
        self.watch = ShortFrameWatch(hass, self.entry, 2, 3)
        self.assembler = DdpAssembler(3, first_led=2, on_length=self.watch.push)

    def send(self, n: int) -> None:
        self.assembler.feed(pkt(leds(n)))

    @property
    def issue(self) -> ir.IssueEntry | None:
        return short_issue(self.hass, self.entry)


@pytest.mark.parametrize(
    ("sent", "key", "missing"),
    [(4, "range_short_partial", "1"), (2, "range_short_missed", "3"), (1, "range_short_missed", "3")],
)
async def test_the_text_follows_where_the_frame_ends(hass: HomeAssistant, sent: int, key: str, missing: str) -> None:
    rig = Rig(hass)
    rig.send(sent)
    assert rig.issue is None
    await window(hass)
    assert rig.issue is not None
    assert rig.issue.translation_key == key
    assert rig.issue.translation_placeholders == {
        "name": "Porch",
        "wled_leds": str(sent),
        "range_end": "5",
        "offset": "2",
        "missing": missing,
    }


@pytest.mark.parametrize("sent", [5, 9])
async def test_a_full_or_longer_frame_raises_nothing(hass: HomeAssistant, sent: int) -> None:
    rig = Rig(hass)
    rig.send(sent)
    await window(hass)
    assert rig.issue is None


async def test_a_header_only_push_neither_arms_nor_clears(hass: HomeAssistant) -> None:
    rig = Rig(hass)
    rig.assembler.feed(pkt())
    await window(hass)
    assert rig.issue is None
    rig.send(4)
    await window(hass)
    rig.assembler.feed(pkt())
    assert rig.issue is not None


async def test_the_window_is_armed_once(hass: HomeAssistant) -> None:
    rig = Rig(hass)
    with patch("custom_components.leafstream.issues.async_call_later", wraps=async_call_later) as arm:
        rig.send(4)
        rig.send(3)
        rig.send(4)
        assert arm.call_count == 1
        await window(hass)
        rig.send(4)
        assert arm.call_count == 1
    assert rig.issue is not None


async def test_a_full_frame_inside_the_window_cancels_it(hass: HomeAssistant) -> None:
    rig = Rig(hass)
    rig.send(4)
    rig.send(5)
    await window(hass)
    assert rig.issue is None


async def test_after_a_clear_a_new_short_frame_needs_a_whole_window(hass: HomeAssistant) -> None:
    rig = Rig(hass)
    rig.send(4)
    await window(hass)
    rig.send(5)
    assert rig.issue is None
    rig.send(4)
    assert rig.issue is None
    await window(hass)
    assert rig.issue is not None


async def test_a_changed_count_refreshes_after_one_more_window_and_keeps_an_ignore(hass: HomeAssistant) -> None:
    rig = Rig(hass)
    rig.send(4)
    await window(hass)
    ir.async_ignore_issue(hass, DOMAIN, f"range_short_{rig.entry.entry_id}", True)
    rig.send(1)
    assert rig.issue is not None
    assert rig.issue.translation_placeholders is not None
    assert rig.issue.translation_placeholders["wled_leds"] == "4"
    await window(hass)
    refreshed = rig.issue
    assert refreshed is not None
    assert refreshed.translation_key == "range_short_missed"
    assert refreshed.translation_placeholders is not None
    assert refreshed.translation_placeholders["wled_leds"] == "1"
    assert refreshed.dismissed_version is not None


async def test_wled_going_idle_cancels_a_pending_window_and_keeps_an_open_issue(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: object
) -> None:
    """One short frame followed by silence raises nothing; an issue already open stays."""
    entry = await load(hass, aioclient_mock, options={CONF_LED_OFFSET: 2})
    b = entry.runtime_data.bridge
    b.short_frames.push(4)
    b._on_idle()
    await window(hass)
    assert short_issue(hass, entry) is None
    b.short_frames.push(4)
    await window(hass)
    b._on_idle()
    assert short_issue(hass, entry) is not None
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_stop_deletes_the_issue_and_cancels_a_pending_window(hass: HomeAssistant) -> None:
    rig = Rig(hass)
    rig.send(4)
    await window(hass)
    rig.send(1)
    rig.watch.stop()
    assert rig.issue is None
    await window(hass)
    assert rig.issue is None


async def test_an_ignore_survives_a_reload_until_a_full_frame(hass: HomeAssistant) -> None:
    rig = Rig(hass)
    rig.send(4)
    await window(hass)
    ir.async_ignore_issue(hass, DOMAIN, f"range_short_{rig.entry.entry_id}", True)
    rig.watch.stop()
    rig.watch = ShortFrameWatch(hass, rig.entry, 2, 3)
    rig.assembler = DdpAssembler(3, first_led=2, on_length=rig.watch.push)
    rig.send(4)
    await window(hass)
    assert rig.issue is not None
    assert rig.issue.dismissed_version is not None
    rig.watch.stop()
    ShortFrameWatch(hass, rig.entry, 2, 3).push(5)
    assert rig.issue is None


async def test_removing_the_entry_deletes_an_ignored_issue(hass: HomeAssistant) -> None:
    rig = Rig(hass)
    rig.entry.add_to_hass(hass)
    rig.send(4)
    await window(hass)
    ir.async_ignore_issue(hass, DOMAIN, f"range_short_{rig.entry.entry_id}", True)
    rig.watch.stop()
    assert rig.issue is not None
    await hass.config_entries.async_remove(rig.entry.entry_id)
    assert rig.issue is None


async def test_unloading_deletes_an_open_issue(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: object
) -> None:
    entry = await load(hass, aioclient_mock, options={CONF_LED_OFFSET: 2})
    await send_ddp(ddp_port(), ddp(*[RED] * 4))
    await until(lambda: entry.runtime_data.bridge.short_frames.wled_leds == 4)
    await window(hass)
    assert short_issue(hass, entry) is not None
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert short_issue(hass, entry) is None
