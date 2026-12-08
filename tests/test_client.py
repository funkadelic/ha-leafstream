"""Tests for the controller HTTP client."""

from typing import Any

import aiohttp
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream.client import AuthError, ConnectError, NanoleafClient, NanoleafError, NanoleafInfo

from .conftest import HOST, TOKEN, base_url, register_controller


async def test_client_reads_info_length_and_enables(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """All three calls succeed and the PUT carries the extControl v2 display body."""
    register_controller(aioclient_mock)
    client = NanoleafClient(async_get_clientsession(hass), HOST, TOKEN)

    info = await client.get_info()
    assert info == NanoleafInfo(
        model="NL73K3", serial="S0000000000", name="Test", firmware="1.0.0", hardware=None, has_panel_layout=False
    )
    assert await client.get_length() == 3
    await client.enable_streaming()

    puts = [call for call in aioclient_mock.mock_calls if call[0] == "PUT"]
    assert len(puts) == 1
    assert puts[0][2] == {"write": {"command": "display", "animType": "extControl", "extControlVersion": "v2"}}


def _client(hass: HomeAssistant) -> NanoleafClient:
    return NanoleafClient(async_get_clientsession(hass), HOST, TOKEN)


def _assert_no_token(err: NanoleafError, caplog: pytest.LogCaptureFixture) -> None:
    """The token is in no message, repr or log line, and nothing is chained."""
    assert TOKEN not in str(err)
    assert TOKEN not in repr(err)
    assert TOKEN not in caplog.text
    assert err.__cause__ is None
    assert err.__suppress_context__ is True
    assert err.__context__ is None


async def test_get_info_maps_optional_fields(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Missing or wrong-typed fields degrade to empty values; panelLayout flips the flag."""
    register_controller(aioclient_mock, root={"model": 5, "firmwareVersion": "", "panelLayout": {}})

    info = await _client(hass).get_info()

    assert info == NanoleafInfo(model="", serial=None, name=None, firmware=None, hardware=None, has_panel_layout=True)


@pytest.mark.parametrize(
    ("method", "path"),
    [("get_info", "/"), ("get_length", "/length"), ("get_effect_select", "/effects/select"), ("get_state", "/")],
)
@pytest.mark.parametrize(
    ("mock_kwargs", "error"),
    [
        ({"status": 401}, AuthError),
        ({"status": 500}, ConnectError),
        ({"exc": TimeoutError()}, ConnectError),
        ({"exc": aiohttp.ClientError(f"{base_url()}/boom")}, ConnectError),
        ({"exc": RuntimeError(f"{base_url()}/boom")}, ConnectError),
        ({"text": "not json"}, ConnectError),
        ({"json": ["not", "a", "dict"]}, ConnectError),
    ],
)
async def test_get_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
    method: str,
    path: str,
    mock_kwargs: dict[str, Any],
    error: type[NanoleafError],
) -> None:
    """Every GET failure maps to AuthError or ConnectError without leaking the token."""
    aioclient_mock.get(f"{base_url()}{path}", **mock_kwargs)

    call = getattr(_client(hass), method)
    with pytest.raises(error) as excinfo:
        await call()

    assert type(excinfo.value) is error
    _assert_no_token(excinfo.value, caplog)


async def test_redirect_is_not_followed(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A 3xx is a bad answer; the token-bearing URL is never re-sent elsewhere."""
    aioclient_mock.get(f"{base_url()}/length", status=302, headers={"Location": "http://198.51.100.1/"})

    client = _client(hass)
    with pytest.raises(ConnectError):
        await client.get_length()
    assert aioclient_mock.call_count == 1


@pytest.mark.parametrize("value", [50.0, True, -1, 65536, "3", None])
async def test_get_length_rejects_bad_counts(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, value: object) -> None:
    """A numLEDs that is not a real int in range is a malformed response."""
    register_controller(aioclient_mock, length={"numLEDs": value})

    client = _client(hass)
    with pytest.raises(ConnectError, match=r"^unexpected response from controller$"):
        await client.get_length()


async def test_get_length_missing_count(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A body without numLEDs is a malformed response."""
    aioclient_mock.get(f"{base_url()}/length", json={})

    client = _client(hass)
    with pytest.raises(ConnectError, match=r"^unexpected response from controller$"):
        await client.get_length()


@pytest.mark.parametrize("value", [0, 65535])
async def test_get_length_accepts_edges(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, value: int) -> None:
    """The bounds themselves are valid counts."""
    register_controller(aioclient_mock, length={"numLEDs": value})

    assert await _client(hass).get_length() == value


async def test_get_effect_select_reads_the_select(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """An empty select is a valid answer."""
    aioclient_mock.get(f"{base_url()}/effects/select", json={"select": ""})
    assert await _client(hass).get_effect_select() == ""


@pytest.mark.parametrize(("value", "mode"), [(True, "effect"), (True, "hs"), (False, "effect"), (True, "ct")])
async def test_get_state_reads_on_and_color_mode(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, value: bool, mode: str
) -> None:
    """The on state and colorMode both come from one GET /."""
    register_controller(aioclient_mock, root={"state": {"on": {"value": value}, "colorMode": mode}})
    assert await _client(hass).get_state() == (value, mode)
    assert aioclient_mock.call_count == 1


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("get_effect_select", "/effects/select", {"select": 3}),
        ("get_effect_select", "/effects/select", {}),
        ("get_state", "/", {"state": {"on": {"value": 1}, "colorMode": "effect"}}),
        ("get_state", "/", {"state": {"on": True, "colorMode": "effect"}}),
        ("get_state", "/", {"state": {"on": {"value": True}}}),
        ("get_state", "/", {"state": {"on": {"value": True}, "colorMode": None}}),
        ("get_state", "/", {"state": []}),
        ("get_state", "/", {}),
        ("get_info", "/", ["not", "a", "dict"]),
    ],
)
async def test_getters_reject_malformed_bodies(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
    method: str,
    path: str,
    body: Any,
) -> None:
    """Only a real str select, a real bool on state, a str colorMode and a JSON object from get_info are believed."""
    aioclient_mock.get(f"{base_url()}{path}", json=body)

    read = getattr(_client(hass), method)
    with pytest.raises(ConnectError) as excinfo:
        await read()

    assert str(excinfo.value) == "unexpected response from controller"
    _assert_no_token(excinfo.value, caplog)


async def test_enable_streaming_success(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A 204 with an empty body is success; the body is never parsed."""
    aioclient_mock.put(f"{base_url()}/effects", status=204, text="")

    await _client(hass).enable_streaming()


@pytest.mark.parametrize(
    ("mock_kwargs", "error"),
    [
        ({"status": 401}, AuthError),
        ({"status": 500}, ConnectError),
        ({"exc": TimeoutError()}, ConnectError),
        ({"exc": aiohttp.ClientError(f"{base_url()}/effects")}, ConnectError),
        ({"exc": RuntimeError(f"{base_url()}/effects")}, ConnectError),
    ],
)
async def test_enable_streaming_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
    mock_kwargs: dict[str, Any],
    error: type[NanoleafError],
) -> None:
    """Every PUT failure maps to AuthError or ConnectError without leaking the token."""
    aioclient_mock.put(f"{base_url()}/effects", **mock_kwargs)

    client = _client(hass)
    with pytest.raises(error) as excinfo:
        await client.enable_streaming()

    assert type(excinfo.value) is error
    _assert_no_token(excinfo.value, caplog)


@pytest.mark.parametrize("host", ["2001:db8::5", "[2001:db8::5]"])
async def test_ipv6_host_is_bracketed(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, host: str) -> None:
    """An IPv6 literal, bare or bracketed, reaches the controller at a valid URL."""
    aioclient_mock.get(f"http://[2001:db8::5]:16021/api/v1/{TOKEN}/length", json={"numLEDs": 3})
    assert await NanoleafClient(async_get_clientsession(hass), host, TOKEN).get_length() == 3
