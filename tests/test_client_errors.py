"""Tests for the client's fixed error messages and request settings."""

import asyncio
import logging
from typing import Any
from unittest.mock import Mock

import aiohttp
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream import client as client_module
from custom_components.leafstream.client import AuthError, ConnectError, NanoleafClient, NanoleafError

from .conftest import HOST, TOKEN, base_url, register_controller


def _client(hass: HomeAssistant) -> NanoleafClient:
    return NanoleafClient(async_get_clientsession(hass), HOST, TOKEN)


@pytest.mark.parametrize(
    ("mock_kwargs", "error", "message"),
    [
        ({"status": 401}, AuthError, "controller rejected the token"),
        ({"status": 500}, ConnectError, "controller answered HTTP 500"),
        ({"status": 300}, ConnectError, "controller answered HTTP 300"),
        ({"exc": aiohttp.ClientError()}, ConnectError, "controller unreachable"),
        ({"exc": TimeoutError()}, ConnectError, "controller unreachable"),
        ({"text": "not json"}, ConnectError, "unexpected response from controller"),
    ],
)
async def test_request_errors_carry_their_fixed_message(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_kwargs: dict[str, Any],
    error: type[NanoleafError],
    message: str,
) -> None:
    """Each failure maps to one fixed, token-free message."""
    aioclient_mock.get(f"{base_url()}/length", **mock_kwargs)

    client = _client(hass)
    with pytest.raises(error) as excinfo:
        await client.get_length()

    assert str(excinfo.value) == message


async def test_a_silent_controller_times_out_as_unreachable(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A controller that never answers is cut off by the request timeout."""
    monkeypatch.setattr(client_module, "REQUEST_TIMEOUT", 0.01)

    async def never_answers(*args: object) -> None:
        await asyncio.Event().wait()

    aioclient_mock.get(f"{base_url()}/length", side_effect=never_answers)

    client = _client(hass)
    async with asyncio.timeout(1):
        with pytest.raises(ConnectError, match=r"^controller unreachable$"):
            await client.get_length()


async def test_requests_never_follow_redirects(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Every call asks aiohttp not to follow redirects, so the token-bearing URL is never re-sent."""
    register_controller(aioclient_mock)
    session = Mock(wraps=async_get_clientsession(hass))
    client = NanoleafClient(session, HOST, TOKEN)

    await client.get_info()
    await client.enable_streaming()

    assert session.request.call_count == 2
    assert all(call.kwargs["allow_redirects"] is False for call in session.request.call_args_list)


async def test_an_unexpected_failure_warns_once_per_streak(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    """The catch-all warns on the first failure of a streak and logs debug after; a good reply ends the streak."""
    caplog.set_level(logging.DEBUG, logger=client_module.__name__)
    aioclient_mock.get(f"{base_url()}/length", text="not json")
    aioclient_mock.get(f"{base_url()}/", json={})
    client = _client(hass)

    for call in (client.get_length, client.get_length, client.get_info, client.get_length):
        if call == client.get_info:
            await call()
        else:
            with pytest.raises(ConnectError):
                await call()

    failed = [r for r in caplog.records if r.name == client_module.__name__]
    assert [r.levelno for r in failed] == [logging.WARNING, logging.DEBUG, logging.WARNING]
    assert {r.getMessage() for r in failed} == {"Nanoleaf request failed with JSONDecodeError"}
    assert TOKEN not in caplog.text
