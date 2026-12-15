"""End to end: frames short of an entry's range raise a Repairs issue, a full frame clears it."""

from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import CONF_LED_OFFSET, DOMAIN, SHORT_FRAMES_TIMEOUT
from custom_components.leafstream.issues import README_WLED_URL

from .conftest import ddp_port, until
from .test_bridge import RED, ddp, load, receiver, send_ddp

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
