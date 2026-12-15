"""Tests for the settings reader."""

from typing import Any

import pytest
from homeassistant.const import CONF_PORT
from pytest_homeassistant.common import MockConfigEntry

from custom_components.leafstream.const import (
    CONF_GAMMA,
    CONF_LED_OFFSET,
    CONF_MAX_FPS,
    CONF_SOURCE_IP,
    CONF_TRANSITION,
    DOMAIN,
    LED_OFFSET_MAX,
)
from custom_components.leafstream.settings import Settings


def settings(data: dict[str, Any] | None = None, options: dict[str, Any] | None = None) -> Settings:
    return Settings.from_entry(MockConfigEntry(domain=DOMAIN, data=data or {}, options=options or {}))


def test_defaults_when_nothing_is_stored() -> None:
    assert settings() == Settings(45, None, 0, 0)


def test_data_only_entry_keeps_working() -> None:
    result = settings({CONF_PORT: 5000, CONF_MAX_FPS: 20, CONF_TRANSITION: 3})
    assert (result.max_fps, result.transition) == (20, 3)


def test_options_only_entry() -> None:
    assert settings(options={CONF_PORT: 5001, CONF_SOURCE_IP: "192.0.2.5", CONF_GAMMA: 2.2}) == Settings(45, "192.0.2.5", 0, 0)


def test_options_win_over_data() -> None:
    result = settings({CONF_PORT: 5000, CONF_MAX_FPS: 20}, {CONF_MAX_FPS: 10})
    assert result.max_fps == 10


@pytest.mark.parametrize(("raw", "expected"), [(0, 1), (100, 60), (30.0, 30), (float("inf"), 1)])
def test_max_fps_is_clamped(raw: float, expected: int) -> None:
    assert settings({CONF_MAX_FPS: raw}).max_fps == expected


@pytest.mark.parametrize(("raw", "expected"), [(-1, 0), (99, 20), (5.0, 5), (float("nan"), 0)])
def test_transition_is_clamped(raw: float, expected: int) -> None:
    assert settings({CONF_TRANSITION: raw}).transition == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(-1, 0), (LED_OFFSET_MAX + 1, LED_OFFSET_MAX), (12.0, 12), (float("inf"), 0), (float("nan"), 0)],
)
def test_led_offset_is_clamped(raw: float, expected: int) -> None:
    result = settings(options={CONF_LED_OFFSET: raw}).led_offset
    assert (result, type(result)) == (expected, int)


@pytest.mark.parametrize("data", [{CONF_SOURCE_IP: ""}, {}])
def test_empty_source_ip_is_none(data: dict[str, Any]) -> None:
    assert settings(data).source_ip is None
