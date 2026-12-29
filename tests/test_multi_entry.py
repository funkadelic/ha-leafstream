"""Two entries, one per controller, side by side on the one DDP listener."""

import asyncio
import logging
import socket
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import patch

import pytest
import pytest_socket
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream import bridge
from custom_components.leafstream.const import CONF_MAX_FPS, CONF_SOURCE_IP, DOMAIN
from custom_components.leafstream.udp import ddp_listener, open_listener

from .conftest import GOLDEN_EXTCONTROL, LOCAL, LOCAL_2, SERIAL_2, TOKEN, add_entry, ddp_port, port_of, register_controller, until
from .test_bridge import BLUE, GREEN, RED, ddp, send_ddp
from .test_issues import issue, silence

pytestmark = pytest.mark.usefixtures("socket_enabled")


@pytest.fixture
async def controllers(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[asyncio.Queue[tuple[bytes, int]]]:
    """A fake controller port both entries send to; each arrival carries its sender's port."""
    pytest_socket.socket_allow_hosts(["127.0.0.1", LOCAL_2])  # the plugin allows only 127.0.0.1
    queue: asyncio.Queue[tuple[bytes, int]] = asyncio.Queue()
    endpoint = await open_listener(0, lambda data, addr: queue.put_nowait((data, addr[1])))
    monkeypatch.setattr(bridge, "NANOLEAF_UDP_PORT", port_of(endpoint))
    yield queue
    await endpoint.close()


def register_second(aioclient_mock: AiohttpClientMocker, leds: int = 3) -> None:
    """Register a controller with leds LEDs on 127.0.0.2."""
    root = {"model": "NL73K3", "serialNo": SERIAL_2, "name": "Test 2", "firmwareVersion": "1.0.0"}
    register_controller(aioclient_mock, LOCAL_2, root=root, length={"numLEDs": leds})


def add_two(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    *,
    options_a: dict[str, Any] | None = None,
    options_b: dict[str, Any] | None = None,
    effects_a: int = 204,
    leds: int = 3,
) -> tuple[MockConfigEntry, MockConfigEntry]:
    """Add entries for controllers with leds LEDs each on 127.0.0.1 and 127.0.0.2."""
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": leds}, effects_status=effects_a)
    register_second(aioclient_mock, leds)
    first = add_entry(hass, LOCAL)
    second = add_entry(hass, LOCAL_2, unique_id=SERIAL_2)
    if options_a:
        hass.config_entries.async_update_entry(first, options=options_a)
    if options_b:
        hass.config_entries.async_update_entry(second, options=options_b)
    return first, second


async def load_two(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, **kwargs: Any
) -> tuple[MockConfigEntry, MockConfigEntry]:
    """Add both entries and set them up together, as HA does at startup."""
    first, second = add_two(hass, aioclient_mock, **kwargs)
    await hass.config_entries.async_setup(first.entry_id)  # sets up every entry of the domain
    await hass.async_block_till_done()
    assert first.state is ConfigEntryState.LOADED
    assert second.state is ConfigEntryState.LOADED
    return first, second


def sender_port(entry: MockConfigEntry) -> int:
    """The source port of an entry's extControl sender."""
    return port_of(entry.runtime_data.bridge._egress.endpoint)


async def arrivals(queue: asyncio.Queue[tuple[bytes, int]], n: int) -> list[int]:
    """The sorted sender ports of the next n datagrams at the controllers."""
    ports = []
    for _ in range(n):
        async with asyncio.timeout(1):
            ports.append((await queue.get())[1])
    return sorted(ports)


def bind_ddp_port() -> None:
    """Bind and release the DDP port; OSError while a listener holds it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("0.0.0.0", ddp_port()))


async def test_two_entries_share_one_listener_until_the_last_unloads(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, controllers: asyncio.Queue[tuple[bytes, int]]
) -> None:
    """One bind serves both entries, one frame reaches both controllers, and the last unload frees the port."""
    first, second = await load_two(hass, aioclient_mock)
    listener = first.runtime_data.bridge._listener
    assert listener is not None
    assert second.runtime_data.bridge._listener is listener
    assert port_of(listener) == ddp_port()

    await send_ddp(ddp_port(), ddp(RED, GREEN, BLUE))
    got = [await asyncio.wait_for(controllers.get(), 1) for _ in range(2)]
    assert sender_port(first) != sender_port(second)
    assert sorted(port for _, port in got) == sorted([sender_port(first), sender_port(second)])
    assert {data for data, _ in got} == {GOLDEN_EXTCONTROL}

    assert await hass.config_entries.async_unload(first.entry_id)
    with pytest.raises(OSError):
        bind_ddp_port()
    assert await hass.config_entries.async_unload(second.entry_id)
    bind_ddp_port()


async def only_one(queue: asyncio.Queue[tuple[bytes, int]]) -> list[int]:
    """The sender port of the next datagram, checking no second one follows."""
    ports = await arrivals(queue, 1)
    next_one = queue.get()
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(next_one, 0.2)
    return ports


async def test_unloading_one_entry_leaves_the_other_streaming(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, controllers: asyncio.Queue[tuple[bytes, int]]
) -> None:
    """After the first entry unloads, frames still reach the second controller."""
    first, second = await load_two(hass, aioclient_mock)
    assert await hass.config_entries.async_unload(first.entry_id)
    await send_ddp(ddp_port(), ddp(GREEN, BLUE, RED))
    assert await only_one(controllers) == [sender_port(second)]
    assert await hass.config_entries.async_unload(second.entry_id)


async def test_reloading_one_entry_keeps_the_listener_open(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, controllers: asyncio.Queue[tuple[bytes, int]]
) -> None:
    """A reload of one entry rejoins the same open listener, and both controllers keep getting frames."""
    first, second = await load_two(hass, aioclient_mock)
    listener = first.runtime_data.bridge._listener
    assert listener is not None
    hass.config_entries.async_schedule_reload(first.entry_id)
    await hass.async_block_till_done()
    assert first.state is ConfigEntryState.LOADED
    assert first.runtime_data.bridge._listener is listener
    assert not listener._protocol.closed.done()
    await send_ddp(ddp_port(), ddp(GREEN, BLUE, RED))
    assert await arrivals(controllers, 2) == sorted([sender_port(first), sender_port(second)])
    for entry in (first, second):
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_pausing_one_entry_leaves_the_other_streaming(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, controllers: asyncio.Queue[tuple[bytes, int]]
) -> None:
    """A paused entry holds the frame while the other sends it."""
    first, second = await load_two(hass, aioclient_mock)
    first.runtime_data.bridge.set_paused(True)
    await send_ddp(ddp_port(), ddp(BLUE, RED, GREEN))
    assert await only_one(controllers) == [sender_port(second)]
    assert first.runtime_data.bridge._held is not None
    for entry in (first, second):
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_rejected_token_on_one_entry_leaves_the_other_streaming(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, controllers: asyncio.Queue[tuple[bytes, int]]
) -> None:
    """A 401 schedules one entry's reload; the other keeps receiving through the first's stop and a second one."""
    first, second = await load_two(hass, aioclient_mock, effects_a=401)
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        await send_ddp(ddp_port(), ddp(RED, GREEN, BLUE))
        await until(lambda: reload.call_count)
        await hass.async_block_till_done(wait_background_tasks=True)
    reload.assert_called_once_with(first.entry_id)
    bridge = first.runtime_data.bridge
    await bridge.async_stop()  # what the reload's unload does
    assert bridge._listener is None
    assert ddp_listener(hass).held
    assert await arrivals(controllers, 1) == [sender_port(second)]  # the frame that drew the 401

    await send_ddp(ddp_port(), ddp(GREEN, BLUE, RED))
    assert await arrivals(controllers, 1) == [sender_port(second)]
    assert await hass.config_entries.async_unload(first.entry_id)  # the second stop releases nothing
    await send_ddp(ddp_port(), ddp(BLUE, RED, GREEN))
    assert await only_one(controllers) == [sender_port(second)]
    assert await hass.config_entries.async_unload(second.entry_id)


async def test_a_source_filter_applies_to_its_own_entry_only(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, controllers: asyncio.Queue[tuple[bytes, int]]
) -> None:
    """Only the filtered entry drops a foreign sender and raises its own no-frames issue."""
    first, second = await load_two(hass, aioclient_mock, options_a={CONF_SOURCE_IP: "192.0.2.50"})
    await send_ddp(ddp_port(), ddp(RED, GREEN, BLUE))
    assert await only_one(controllers) == [sender_port(second)]
    a, b = first.runtime_data.bridge, second.runtime_data.bridge
    assert (a.foreign_dropped, a.receiving) == (1, False)
    assert (b.foreign_dropped, b.receiving) == (0, True)
    await silence(hass)
    raised = issue(hass, first)
    assert raised is not None
    assert raised.translation_key == "no_frames_filtered"
    assert issue(hass, second) is None
    for entry in (first, second):
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_listener_errors_show_on_every_entry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, controllers: asyncio.Queue[tuple[bytes, int]]
) -> None:
    """A socket error on the shared listener counts on each entry."""
    first, second = await load_two(hass, aioclient_mock)
    listener = first.runtime_data.bridge._listener
    assert listener is not None
    listener._protocol.error_received(OSError("refused"))
    assert [e.runtime_data.bridge.error_counts()["udp_listener"] for e in (first, second)] == [1, 1]
    for entry in (first, second):
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_failing_callback_counts_only_on_its_own_entry(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    controllers: asyncio.Queue[tuple[bytes, int]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """One entry's raising callback raises its own count and warns once; the other entry still gets the frame."""
    caplog.set_level(logging.DEBUG, logger="custom_components.leafstream.udp")
    first, second = await load_two(hass, aioclient_mock)
    with patch.object(first.runtime_data.bridge._assembler, "feed", side_effect=ValueError("boom")):
        await send_ddp(ddp_port(), ddp(RED, GREEN, BLUE), ddp(RED, GREEN, BLUE))
        await until(lambda: first.runtime_data.bridge.error_counts()["udp_listener"] == 2)
    assert second.runtime_data.bridge.error_counts()["udp_listener"] == 0
    assert second.runtime_data.bridge.receiving
    assert [r.levelno for r in caplog.records if r.msg == "UDP %s failed"] == [logging.WARNING, logging.DEBUG]
    for entry in (first, second):
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_taken_port_retries_every_entry_and_both_recover(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, controllers: asyncio.Queue[tuple[bytes, int]]
) -> None:
    """With the DDP port held elsewhere every entry retries, and both load once it frees."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as holder:
        holder.bind(("0.0.0.0", ddp_port()))
        first, second = add_two(hass, aioclient_mock)
        await hass.config_entries.async_setup(first.entry_id)
        await hass.async_block_till_done()
        for entry in (first, second):
            assert entry.state is ConfigEntryState.SETUP_RETRY
            assert entry.error_reason_translation_key == "sockets_unavailable"
            assert entry.error_reason_translation_placeholders == {"port": str(ddp_port())}
        assert not ddp_listener(hass).held

    for entry in (first, second):
        assert await hass.config_entries.async_reload(entry.entry_id)
    assert first.runtime_data.bridge._listener is second.runtime_data.bridge._listener
    for entry in (first, second):
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_second_controller_is_added_while_the_first_streams(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, controllers: asyncio.Queue[tuple[bytes, int]]
) -> None:
    """The flow adds a second controller against the real port probe; the same controller is refused."""
    register_controller(aioclient_mock, LOCAL, length={"numLEDs": 3})
    register_second(aioclient_mock)
    first = add_entry(hass, LOCAL)
    await hass.config_entries.async_setup(first.entry_id)
    await hass.async_block_till_done()
    assert ddp_listener(hass).held

    flows = hass.config_entries.flow
    result = await flows.async_init(DOMAIN, context={"source": "user"})
    result = await flows.async_configure(result["flow_id"], {CONF_HOST: LOCAL_2})
    result = await flows.async_configure(result["flow_id"], {"next_step_id": "manual_token"})
    result = await flows.async_configure(result["flow_id"], {CONF_TOKEN: TOKEN})
    result = await flows.async_configure(result["flow_id"], {CONF_MAX_FPS: 20})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    second = next(e for e in hass.config_entries.async_entries(DOMAIN) if e.unique_id == SERIAL_2)
    assert second.state is ConfigEntryState.LOADED
    assert second.runtime_data.bridge._listener is first.runtime_data.bridge._listener

    result = await flows.async_init(DOMAIN, context={"source": "user"})
    result = await flows.async_configure(result["flow_id"], {CONF_HOST: LOCAL})
    result = await flows.async_configure(result["flow_id"], {"next_step_id": "manual_token"})
    result = await flows.async_configure(result["flow_id"], {CONF_TOKEN: TOKEN})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 2
    for entry in (first, second):
        assert await hass.config_entries.async_unload(entry.entry_id)
