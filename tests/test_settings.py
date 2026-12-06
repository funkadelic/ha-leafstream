"""Tests for the settings reader."""

from typing import Any

import pytest
from homeassistant.const import CONF_PORT
from pytest_homeassistant.common import MockConfigEntry

from custom_components.leafstream.const import (
    CONF_GAMMA,
    CONF_MAX_FPS,
    CONF_SOURCE_IP,
    CONF_TRANSITION,
    DEFAULT_GAMMA,
    DEFAULT_MAX_FPS,
    DEFAULT_PORT,
    DEFAULT_TRANSITION,
    DOMAIN,
    MAX_FPS_MAX,
    MAX_FPS_MIN,
    TRANSITION_MAX,
)
from custom_components.leafstream.settings import Settings


def settings(data: dict[str, Any] | None = None, options: dict[str, Any] | None = None) -> Settings:
    return Settings.from_entry(MockConfigEntry(domain=DOMAIN, data=data or {}, options=options or {}))


def test_defaults_when_nothing_is_stored() -> None:
    assert settings() == Settings(DEFAULT_PORT, DEFAULT_MAX_FPS, None, DEFAULT_GAMMA, DEFAULT_TRANSITION)


def test_data_only_entry_keeps_working() -> None:
    result = settings({CONF_PORT: 5000, CONF_MAX_FPS: 20, CONF_TRANSITION: 3})
    assert (result.port, result.max_fps, result.transition) == (5000, 20, 3)


def test_options_only_entry() -> None:
    assert settings(options={CONF_PORT: 5001, CONF_SOURCE_IP: "192.0.2.5", CONF_GAMMA: 2.2}) == Settings(
        5001, DEFAULT_MAX_FPS, "192.0.2.5", 2.2, DEFAULT_TRANSITION
    )


def test_options_win_over_data() -> None:
    result = settings({CONF_PORT: 5000, CONF_MAX_FPS: 20}, {CONF_MAX_FPS: 10})
    assert (result.port, result.max_fps) == (5000, 10)


@pytest.mark.parametrize(("raw", "expected"), [(0, MAX_FPS_MIN), (100, MAX_FPS_MAX), (30.0, 30)])
def test_max_fps_is_clamped(raw: float, expected: int) -> None:
    assert settings({CONF_MAX_FPS: raw}).max_fps == expected


@pytest.mark.parametrize(("raw", "expected"), [(-1, 0), (99, TRANSITION_MAX), (5.0, 5)])
def test_transition_is_clamped(raw: float, expected: int) -> None:
    assert settings({CONF_TRANSITION: raw}).transition == expected


@pytest.mark.parametrize(("raw", "expected"), [(0.5, 1.0), (9, 3.0), (2.26, 2.3)])
def test_gamma_is_clamped_and_rounded(raw: float, expected: float) -> None:
    assert settings({CONF_GAMMA: raw}).gamma == expected


@pytest.mark.parametrize("data", [{CONF_SOURCE_IP: ""}, {}])
def test_empty_source_ip_is_none(data: dict[str, Any]) -> None:
    assert settings(data).source_ip is None
