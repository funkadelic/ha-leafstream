"""Tests for the controller HTTP client."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.client import NanoleafClient, NanoleafInfo

from .conftest import HOST, TOKEN, register_controller


async def test_client_reads_info_length_and_enables(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """All three calls succeed and the PUT carries the extControl v2 display body."""
    register_controller(aioclient_mock)
    client = NanoleafClient(async_get_clientsession(hass), HOST, TOKEN)

    info = await client.get_info()
    assert info == NanoleafInfo(model="NL73K3", serial="S0000000000", name="Test", firmware="1.0.0", has_panel_layout=False)
    assert await client.get_length() == 3
    await client.enable_streaming()

    puts = [call for call in aioclient_mock.mock_calls if call[0] == "PUT"]
    assert len(puts) == 1
    assert puts[0][2]["write"]["extControlVersion"] == "v2"
