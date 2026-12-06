"""DEBUG-level sweep: every HTTP error path, fed errors whose text carries the token URL, logs no token."""

import asyncio
import logging
from collections.abc import Callable, Iterator
from typing import Any

import aiohttp
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.core import HomeAssistant
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream import status, watcher
from custom_components.leafstream.const import DOMAIN

from .conftest import GOLDEN_DDP, LOCAL, TOKEN, add_entry, base_url, register_controller
from .test_bridge import load, receiver, send_ddp
from .test_status import until

__all__ = ["receiver"]

URL = f"{base_url(LOCAL)}/"


def client_error() -> aiohttp.ClientError:
    return aiohttp.ClientConnectionError(f"Cannot connect to host {URL}")


def timeout() -> TimeoutError:
    return TimeoutError(f"Timed out reading {URL}")


@pytest.fixture(autouse=True)
def debug(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    """Capture DEBUG before the code under test runs; no token in any captured line afterwards."""
    caplog.set_level(logging.DEBUG)
    yield
    # caplog.text here holds teardown records only, so format the earlier phases too, tracebacks included.
    records = [*caplog.get_records("setup"), *caplog.get_records("call"), *caplog.records]
    assert records
    text = "\n".join(logging.Formatter().format(record) for record in records)
    assert TOKEN not in text


@pytest.mark.parametrize(
    ("path", "answer", "state"),
    [
        ("/", {"status": 401}, ConfigEntryState.SETUP_ERROR),
        ("/", {"status": 500}, ConfigEntryState.SETUP_RETRY),
        ("/", {"exc": client_error()}, ConfigEntryState.SETUP_RETRY),
        ("/", {"exc": timeout()}, ConfigEntryState.SETUP_RETRY),
        ("/", {"text": "{not json"}, ConfigEntryState.SETUP_RETRY),
        ("/length", {"exc": client_error()}, ConfigEntryState.SETUP_RETRY),
    ],
)
async def test_setup_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, path: str, answer: dict[str, Any], state: ConfigEntryState
) -> None:
    aioclient_mock.get(f"{base_url(LOCAL)}{path}", **answer)  # registered first, so it wins
    register_controller(aioclient_mock, LOCAL)
    entry = add_entry(hass, port=4048)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is state
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.usefixtures("socket_enabled")
@pytest.mark.parametrize("answer", [{"status": 500}, {"exc": client_error()}])
async def test_display_enable_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
    receiver: asyncio.Queue[bytes],
    answer: dict[str, Any],
) -> None:
    aioclient_mock.put(f"{base_url(LOCAL)}/effects", **answer)
    entry = await load(hass, aioclient_mock)
    await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await until(lambda: "Could not turn on Nanoleaf streaming" in caplog.text)
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.usefixtures("socket_enabled")
@pytest.mark.parametrize(
    ("patch", "streaming", "line"),
    [
        ((watcher, "POLL_INTERVAL", 0.02), True, "Nanoleaf poll failed"),
        ((status, "PROBE_INTERVAL", 0.02), False, "Nanoleaf controller is unreachable"),
    ],
)
async def test_watcher_and_probe_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
    receiver: asyncio.Queue[bytes],
    monkeypatch: pytest.MonkeyPatch,
    patch: tuple[Any, str, float],
    streaming: bool,
    line: str,
) -> None:
    monkeypatch.setattr(*patch)
    entry = await load(hass, aioclient_mock)
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL, exc=client_error())
    register_controller(aioclient_mock, LOCAL)
    if streaming:
        await send_ddp(entry.data[CONF_PORT], GOLDEN_DDP)
    await until(lambda: line in caplog.text)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def _user(hass: HomeAssistant) -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: LOCAL})
    return dict(await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: TOKEN}))


async def _reauth(hass: HomeAssistant) -> dict[str, Any]:
    result = await add_entry(hass, port=4048).start_reauth_flow(hass)
    return dict(await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: TOKEN}))


async def _reconfigure(hass: HomeAssistant) -> dict[str, Any]:
    result = await add_entry(hass, port=4048).start_reconfigure_flow(hass)
    return dict(await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: LOCAL, CONF_TOKEN: TOKEN}))


@pytest.mark.parametrize("flow", [_user, _reauth, _reconfigure])
@pytest.mark.parametrize(("answer", "error"), [({"status": 401}, "invalid_auth"), ({"exc": client_error()}, "cannot_connect")])
async def test_flow_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    flow: Callable[[HomeAssistant], Any],
    answer: dict[str, Any],
    error: str,
) -> None:
    aioclient_mock.get(URL, **answer)
    result = await flow(hass)
    assert result["errors"] == {"base": error}
