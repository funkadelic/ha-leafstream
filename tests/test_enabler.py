"""Tests for the lazy streaming enabler."""

from unittest.mock import AsyncMock, Mock

from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.client import NanoleafClient
from custom_components.leafstream.const import DOMAIN
from custom_components.leafstream.enabler import StreamEnabler

from .conftest import HOST, TOKEN, register_controller


class Clock:
    """A settable clock."""

    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def _enabler(hass: HomeAssistant, clock: Clock, on_enabled: Mock, on_rejected: AsyncMock) -> StreamEnabler:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: HOST, CONF_TOKEN: TOKEN})
    entry.add_to_hass(hass)
    client = NanoleafClient(async_get_clientsession(hass), HOST, TOKEN)
    return StreamEnabler(hass, entry, client, on_enabled, on_rejected, clock=clock)


def _puts(aioclient_mock: AiohttpClientMocker) -> int:
    return len([call for call in aioclient_mock.mock_calls if call[0] == "PUT"])


async def test_first_frame_enables_once(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Three quick frames start one PUT; success enables and later frames start none."""
    register_controller(aioclient_mock)
    on_enabled = Mock()
    enabler = _enabler(hass, Clock(), on_enabled, AsyncMock())

    for _ in range(3):
        enabler.on_frame()
    await hass.async_block_till_done(wait_background_tasks=True)

    assert _puts(aioclient_mock) == 1
    assert enabler.enabled
    on_enabled.assert_called_once_with()

    enabler.on_frame()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _puts(aioclient_mock) == 1
