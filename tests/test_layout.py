"""Tests for the LED layout Repairs issue."""

import asyncio

import pytest
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.const import CONF_LED_COUNT, CONF_LED_OFFSET, CONF_SOURCE_IP, DOMAIN
from custom_components.leafstream.layout import README_LAYOUT_URL, check_layout, layout_fault

from .conftest import LOCAL, register_controller
from .test_multi_entry import add_two, controllers, load_two, register_second

pytestmark = pytest.mark.usefixtures("socket_enabled")
__all__ = ["controllers"]


def layout_issues(hass: HomeAssistant) -> list[ir.IssueEntry]:
    """The layout issues in the registry."""
    issues = ir.async_get(hass).issues
    return [i for (domain, issue_id), i in issues.items() if domain == DOMAIN and issue_id.startswith("layout_")]


async def test_overlapping_entries_raise_one_issue_and_a_corrected_offset_clears_it(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, controllers: asyncio.Queue[tuple[bytes, int]]
) -> None:
    """Both titles and ranges are listed; moving the second range and reloading clears the issue."""
    first, second = add_two(hass, aioclient_mock)
    hass.config_entries.async_update_entry(first, title="Porch")
    hass.config_entries.async_update_entry(second, title="Garage")
    await hass.config_entries.async_setup(first.entry_id)
    await hass.async_block_till_done()

    (found,) = layout_issues(hass)
    assert found.translation_key == "layout"
    assert found.learn_more_url == README_LAYOUT_URL
    assert found.is_persistent is False
    assert found.translation_placeholders == {"ranges": "- Garage: 0-2\n- Porch: 0-2"}

    hass.config_entries.async_update_entry(second, options={CONF_LED_OFFSET: 3})
    assert await hass.config_entries.async_reload(second.entry_id)
    await hass.async_block_till_done()
    assert layout_issues(hass) == []

    for entry in (first, second):
        assert await hass.config_entries.async_unload(entry.entry_id)


def stored(
    hass: HomeAssistant, count: int | None, offset: int = 0, disabled_by: ConfigEntryDisabler | None = None
) -> MockConfigEntry:
    """An unloaded entry with a stored LED count and offset."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=f"Entry {offset}",
        data={} if count is None else {CONF_LED_COUNT: count},
        options={CONF_LED_OFFSET: offset},
        disabled_by=disabled_by,
    )
    entry.add_to_hass(hass)
    return entry


@pytest.mark.parametrize(
    ("spans", "fault"),
    [
        ([], False),
        ([(0, 3)], False),
        ([(5, 8)], False),
        ([(0, 3), (3, 6)], False),
        ([(3, 6), (0, 3)], False),
        ([(5, 8), (8, 11)], False),
        ([(0, 3), (0, 3)], True),
        ([(0, 3), (2, 5)], True),
        ([(0, 3), (5, 8)], True),
        ([(0, 10), (2, 5)], True),
        ([(0, 3), (3, 6), (7, 9)], True),
    ],
)
def test_layout_fault(spans: list[tuple[int, int]], fault: bool) -> None:
    """Overlaps and gaps are faults; a lone span, adjacent spans and a non-zero start are not."""
    assert layout_fault(spans) is fault


def test_entries_without_a_count_are_not_judged_but_disabled_ones_with_a_count_are(hass: HomeAssistant) -> None:
    """A never-set-up entry has no range; a disabled one keeps its stored range."""
    stored(hass, 3)
    stored(hass, None, 3)
    check_layout(hass)
    assert layout_issues(hass) == []
    stored(hass, 3, 0, ConfigEntryDisabler.USER)
    check_layout(hass)
    assert len(layout_issues(hass)) == 1


def test_each_wled_source_is_judged_on_its_own(hass: HomeAssistant) -> None:
    """Entries fed by different WLEDs never overlap; only the faulty WLED's entries are listed."""
    for title, source in (("A", "192.0.2.1"), ("B", "192.0.2.2"), ("C", None)):
        entry = stored(hass, 3)
        hass.config_entries.async_update_entry(entry, title=title, options={CONF_SOURCE_IP: source} if source else {})
    check_layout(hass)
    assert layout_issues(hass) == []
    late = stored(hass, 3)
    hass.config_entries.async_update_entry(late, title="D", options={CONF_SOURCE_IP: "192.0.2.2"})
    check_layout(hass)
    (found,) = layout_issues(hass)
    assert found.translation_placeholders == {"ranges": "- B: 0-2\n- D: 0-2"}


def test_a_changed_range_gets_a_new_id_and_drops_an_ignored_old_one(hass: HomeAssistant) -> None:
    """An Ignore cannot hide a different mistake, and a clean layout leaves nothing behind."""
    stored(hass, 3)
    second = stored(hass, 3)
    check_layout(hass)
    (old,) = layout_issues(hass)
    ir.async_ignore_issue(hass, DOMAIN, old.issue_id, True)
    hass.config_entries.async_update_entry(second, options={CONF_LED_OFFSET: 1})
    check_layout(hass)
    (new,) = layout_issues(hass)
    assert new.issue_id != old.issue_id
    assert new.dismissed_version is None
    ir.async_ignore_issue(hass, DOMAIN, new.issue_id, True)
    hass.config_entries.async_update_entry(second, options={CONF_LED_OFFSET: 3})
    check_layout(hass)
    assert layout_issues(hass) == []


def test_the_removed_entry_is_left_out_even_while_still_registered(hass: HomeAssistant) -> None:
    """The remove hook may still see the entry in the registry."""
    stored(hass, 3)
    second = stored(hass, 3)
    check_layout(hass)
    assert len(layout_issues(hass)) == 1
    check_layout(hass, removed=second.entry_id)
    assert layout_issues(hass) == []


async def test_removing_an_entry_clears_the_issue_it_caused(hass: HomeAssistant) -> None:
    """Remove re-judges the layout without the removed entry."""
    stored(hass, 3)
    second = stored(hass, 3)
    check_layout(hass)
    assert len(layout_issues(hass)) == 1
    await hass.config_entries.async_remove(second.entry_id)
    assert layout_issues(hass) == []


async def test_an_ignore_survives_a_reload_and_an_unload_of_both_entries(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, controllers: asyncio.Queue[tuple[bytes, int]]
) -> None:
    """Re-judging an unchanged layout keeps the dismissal."""
    first, second = await load_two(hass, aioclient_mock)
    (found,) = layout_issues(hass)
    ir.async_ignore_issue(hass, DOMAIN, found.issue_id, True)
    assert await hass.config_entries.async_reload(first.entry_id)
    await hass.async_block_till_done()
    for entry in (first, second):
        assert await hass.config_entries.async_unload(entry.entry_id)
    (kept,) = layout_issues(hass)
    assert kept.issue_id == found.issue_id
    assert kept.dismissed_version is not None


async def test_a_new_led_count_at_setup_raises_the_issue_and_moves_no_offset(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, controllers: asyncio.Queue[tuple[bytes, int]]
) -> None:
    """A controller reporting more LEDs turns adjacent ranges into an overlap; offsets stay as set."""
    first, second = await load_two(hass, aioclient_mock, options_b={CONF_LED_OFFSET: 3})
    assert layout_issues(hass) == []
    aioclient_mock.clear_requests()
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": 5})
    register_second(aioclient_mock)
    assert await hass.config_entries.async_reload(first.entry_id)
    await hass.async_block_till_done()
    assert len(layout_issues(hass)) == 1
    assert second.options[CONF_LED_OFFSET] == 3
    assert CONF_LED_OFFSET not in first.options
    for entry in (first, second):
        assert await hass.config_entries.async_unload(entry.entry_id)
