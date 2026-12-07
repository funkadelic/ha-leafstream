"""Tests for the streaming watcher: classification, the poll tick, and recovery end to end."""

import asyncio
import logging
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import aiohttp
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse
from yarl import URL

from custom_components.leafstream import bridge, egress, watcher
from custom_components.leafstream.client import AuthError, ConnectError
from custom_components.leafstream.const import DOMAIN
from custom_components.leafstream.idle import IDLE_TIMEOUT
from custom_components.leafstream.watcher import POLL_INTERVAL, StreamWatcher, Verdict, classify

from .conftest import LOCAL, SERIAL, base_url, calls, register_controller
from .test_bridge import BLUE, GREEN, RED, arrives, ddp, ext, load, receiver, send_ddp
from .test_idle import fake_idle
from .test_pacer import FakeClock
from .test_switch import sent, settle, turn

__all__ = ["receiver"]

SCENE = "Jolly Holiday"


@pytest.mark.parametrize(
    ("select", "mode", "on", "gap_seen", "verdict"),
    [
        ("", "effect", True, False, Verdict.OK),
        (SCENE, "effect", True, False, Verdict.YIELD),
        (SCENE, "effect", True, True, Verdict.REENABLE),
        ("", "effect", True, True, Verdict.REENABLE),
        ("", "effect", False, False, Verdict.YIELD),
        (SCENE, "effect", False, True, Verdict.YIELD),
        ("", "hs", True, False, Verdict.YIELD),
        ("", "ct", True, False, Verdict.YIELD),
        ("", "hs", True, True, Verdict.REENABLE),
        ("", "hs", False, False, Verdict.YIELD),
        ("", "rgb", True, False, Verdict.OK),
    ],
)
def test_classify(select: str, mode: str, on: bool, gap_seen: bool, verdict: Verdict) -> None:
    """Lights off yields, then a gap re-enables; an empty select streams only in effect mode, or an unknown one."""
    assert classify(select, mode, on, gap_seen) is verdict


def make(
    hass: HomeAssistant, select: list[Any], power: list[bool] | None = None, mode: str = "effect", **callbacks: Any
) -> tuple[FakeClock, Mock, AsyncMock, StreamWatcher]:
    """A started watcher on a fake clock whose client answers select and state reads in order."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    client = AsyncMock()
    client.get_effect_select.side_effect = select
    client.get_state.side_effect = [(on, mode) for on in power or [True] * len(select)]
    clock, on_verdict = FakeClock(), Mock()
    stream_watcher = StreamWatcher(hass, entry, client, on_verdict, AsyncMock(), clock=clock, **callbacks)
    stream_watcher.start()
    return clock, on_verdict, client, stream_watcher


async def tick(hass: HomeAssistant, clock: FakeClock, times: int = 1) -> None:
    for _ in range(times):
        clock.advance_to(clock.now + POLL_INTERVAL)
        await hass.async_block_till_done(wait_background_tasks=True)


async def test_ok_keeps_polling(hass: HomeAssistant) -> None:
    """Streaming answers schedule the next poll after each completes, and nothing else."""
    clock, on_verdict, client, sw = make(hass, ["", "", ""])
    await tick(hass, clock, 3)
    assert client.get_effect_select.await_count == 3
    assert [h.due for h in clock.calls] == [POLL_INTERVAL * n for n in range(1, 5)]
    on_verdict.assert_not_called()
    sw.stop()


async def test_failed_poll_then_scene_reenables_and_stops(hass: HomeAssistant) -> None:
    """A gap followed by a scene name is a reboot; the watcher reports it and stops polling."""
    clock, on_verdict, client, _sw = make(hass, [ConnectError("x"), SCENE])
    await tick(hass, clock, 3)
    on_verdict.assert_called_once_with(Verdict.REENABLE)
    assert client.get_effect_select.await_count == 2


@pytest.mark.parametrize(("select", "mode"), [(SCENE, "effect"), ("", "hs"), ("", "ct")], ids=["scene", "color", "white"])
async def test_scene_or_solid_color_without_gap_yields(hass: HomeAssistant, select: str, mode: str) -> None:
    clock, on_verdict, _client, _sw = make(hass, [select], mode=mode)
    await tick(hass, clock)
    on_verdict.assert_called_once_with(Verdict.YIELD)


async def test_restart_forgets_the_gap(hass: HomeAssistant) -> None:
    """A gap seen before a stop does not turn a later scene into a re-enable."""
    clock, on_verdict, _client, sw = make(hass, [ConnectError("x"), SCENE])
    await tick(hass, clock)
    sw.stop()
    sw.start()
    sw.start()  # already running: no second tick
    await tick(hass, clock, 2)
    on_verdict.assert_called_once_with(Verdict.YIELD)


async def test_single_off_read_waits_and_two_yield(hass: HomeAssistant) -> None:
    """One off read right after a change may be stale; two in a row are settled."""
    clock, on_verdict, _client, _sw = make(hass, ["", "", "", ""], [False, True, False, False])
    await tick(hass, clock, 3)
    on_verdict.assert_not_called()
    await tick(hass, clock)
    on_verdict.assert_called_once_with(Verdict.YIELD)


async def test_lights_off_yields_without_reading_the_select(hass: HomeAssistant) -> None:
    """A lit poll reads the select; two off reads yield even while the select request fails."""
    clock, on_verdict, client, _sw = make(hass, ["", ConnectError("x"), ConnectError("x")], [True, False, False])
    await tick(hass, clock, 3)
    on_verdict.assert_called_once_with(Verdict.YIELD)
    assert client.get_effect_select.await_count == 1


async def test_rejected_token_hands_off_and_stops_polling(hass: HomeAssistant) -> None:
    """A 401 on a poll awaits on_rejected once and schedules no next tick."""
    clock, on_verdict, client, sw = make(hass, [""])
    client.get_state.side_effect = AuthError("x")
    await tick(hass, clock, 2)
    sw._on_rejected.assert_awaited_once_with()  # type: ignore[attr-defined]
    assert len(clock.calls) == 1
    on_verdict.assert_not_called()


@pytest.mark.parametrize(
    ("failure", "expected"),
    [(None, (1, 0)), (ConnectError("x"), (0, 1)), (AuthError("x"), (0, 0))],
    ids=["ok", "miss", "rejected"],
)
async def test_polls_report_liveness_to_the_status(
    hass: HomeAssistant, failure: Exception | None, expected: tuple[int, int]
) -> None:
    """A good poll calls on_ok, an unreachable one on_miss, a rejected token neither."""
    on_ok, on_miss = Mock(), Mock()
    clock, _, client, _ = make(hass, [""], on_ok=on_ok, on_miss=on_miss)
    if failure:
        client.get_state.side_effect = failure
    await tick(hass, clock)
    actual = (on_ok.call_count, on_miss.call_count)
    assert actual == expected


async def test_stop_cancels_pending_tick_and_inflight_poll(hass: HomeAssistant) -> None:
    """Nothing polls or reports after stop, even with a poll in flight."""
    gate = asyncio.Event()

    async def blocked() -> tuple[bool, str]:
        await gate.wait()
        return True, "effect"

    clock, on_verdict, client, sw = make(hass, [SCENE])
    client.get_state.side_effect = blocked
    clock.advance_to(POLL_INTERVAL)
    await asyncio.sleep(0)
    sw.stop()
    gate.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert client.get_effect_select.await_count == 0

    sw.start()
    sw.stop()
    await tick(hass, clock, 2)
    assert client.get_state.await_count == 1
    on_verdict.assert_not_called()


ROOT = {"model": "NL73K3", "serialNo": "S0000000000", "name": "Test", "firmwareVersion": "1.0.0"}
ON = {**ROOT, "state": {"on": {"value": True}, "colorMode": "effect"}}
OFF = {**ROOT, "state": {"on": {"value": False}, "colorMode": "effect"}}
SOLID = {**ROOT, "state": {"on": {"value": True}, "colorMode": "hs"}}


def script(aioclient_mock: AiohttpClientMocker, path: str, answers: list[Any]) -> asyncio.Event:
    """Answer GETs of path in order, the last answer repeating; the event is set as the one before it is served.

    Register before the controller: the first matching mock wins.
    """
    played = asyncio.Event()

    async def answer(method: str, url: URL, data: object) -> AiohttpClientMockResponse:
        outcome = answers.pop(0) if len(answers) > 1 else answers[0]
        if len(answers) == 1:
            played.set()
        if isinstance(outcome, Exception):
            raise outcome
        return AiohttpClientMockResponse(method, url, json=outcome)

    aioclient_mock.get(f"{base_url(LOCAL)}{path}", side_effect=answer)
    return played


async def played_out(hass: HomeAssistant, played: asyncio.Event) -> None:
    """Wait for a script to reach its last answer and for the poll that read it to finish."""
    async with asyncio.timeout(2):
        await played.wait()
    await hass.async_block_till_done(wait_background_tasks=True)


def polls(aioclient_mock: AiohttpClientMocker) -> int:
    """Reads of the select and of GET / (the on state)."""
    return calls(aioclient_mock, "GET", "/effects/select") + calls(aioclient_mock, "GET", "/")


@pytest.fixture
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(watcher, "POLL_INTERVAL", 0.02)
    monkeypatch.setattr(egress, "KEYFRAME_INTERVAL", 60)


FRAME, FULL = ddp(RED, GREEN, BLUE), ext((0, RED), (1, GREEN), (2, BLUE))


@pytest.mark.usefixtures("socket_enabled", "fast")
async def test_reboot_reenables_with_a_fresh_put_and_full_frame(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes]
) -> None:
    """Streaming, a failed poll, then a scene: the next frame sends a new display PUT and a full frame."""
    script(aioclient_mock, "/", [ON])
    played = script(aioclient_mock, "/effects/select", [{"select": ""}, aiohttp.ClientError(), {"select": SCENE}, {"select": ""}])
    entry = await load(hass, aioclient_mock)
    await send_ddp(entry.data[CONF_PORT], FRAME)
    assert await arrives(receiver) == FULL

    await played_out(hass, played)
    assert calls(aioclient_mock, "PUT", "/effects") == 1

    await send_ddp(entry.data[CONF_PORT], FRAME)
    assert await arrives(receiver) == FULL
    assert calls(aioclient_mock, "PUT", "/effects") == 2
    assert await hass.config_entries.async_unload(entry.entry_id)


async def yielded(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, power: list[Any], select: str) -> MockConfigEntry:
    """Stream one frame and wait until the scripted poll answers make the bridge yield."""
    played = script(aioclient_mock, "/", list(power))  # copy: mutmut reruns parametrized cases in one process
    script(aioclient_mock, "/effects/select", [{"select": select}])
    entry = await load(hass, aioclient_mock)
    await send_ddp(entry.data[CONF_PORT], FRAME)
    await played_out(hass, played)
    return entry


async def assert_latched(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry) -> None:
    """Frames after a yield send nothing, start no display PUT and no poll."""
    before = polls(aioclient_mock)
    await send_ddp(entry.data[CONF_PORT], FRAME)
    await settle(hass)
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry), polls(aioclient_mock)) == (1, 1, before)


@pytest.mark.usefixtures("socket_enabled", "fast")
@pytest.mark.parametrize(
    ("power", "select"),
    [([ON, ON, ON], SCENE), ([ON, OFF, OFF, OFF], ""), ([ON, SOLID, SOLID], "")],
    ids=["scene", "lights_off", "solid_color"],
)
async def test_yield_holds_until_wled_idles(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch, power: list[Any], select: str
) -> None:
    """A scene pick, a solid color, or two off reads in a row, yields; only WLED going quiet and restarting re-arms."""
    clock = fake_idle(monkeypatch)
    entry = await yielded(hass, aioclient_mock, power, select)
    await assert_latched(hass, aioclient_mock, entry)

    clock.advance_to(IDLE_TIMEOUT)
    await send_ddp(entry.data[CONF_PORT], FRAME)
    await settle(hass)
    assert (calls(aioclient_mock, "PUT", "/effects"), sent(entry)) == (2, 2)
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.usefixtures("socket_enabled", "fast")
@pytest.mark.parametrize(
    ("services", "after"), [(["turn_on", "turn_off"], (2, 2)), (["turn_off"], (1, 1))], ids=["toggle", "noop_off"]
)
async def test_pause_toggle_clears_a_yield(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, services: list[str], after: tuple[int, int]
) -> None:
    """Pausing and resuming after a scene pick re-arms; turning off an already-off switch keeps the yield."""
    entry = await yielded(hass, aioclient_mock, [ON, ON, ON], SCENE)
    await assert_latched(hass, aioclient_mock, entry)

    entity_id = er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{SERIAL}_paused")
    assert entity_id is not None
    for service in services:
        await turn(hass, entity_id, service)
    await send_ddp(entry.data[CONF_PORT], FRAME)
    await settle(hass)
    assert after == (calls(aioclient_mock, "PUT", "/effects"), sent(entry))
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.usefixtures("socket_enabled", "fast")
@pytest.mark.parametrize("stop", ["idle", "pause"])
async def test_no_polls_before_streaming_or_once_idle_or_paused(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch, stop: str
) -> None:
    """The controller sees no poll before the display PUT, nor after an idle release or a pause."""
    if stop == "idle":
        monkeypatch.setattr(bridge, "IDLE_TIMEOUT", 0.1)
    played = script(aioclient_mock, "/", [ON, ON, ON])
    script(aioclient_mock, "/effects/select", [{"select": ""}])
    entry = await load(hass, aioclient_mock)
    await asyncio.sleep(0.1)
    assert calls(aioclient_mock, "GET", "/effects/select") == 0

    await send_ddp(entry.data[CONF_PORT], FRAME)
    await played_out(hass, played)
    if stop == "pause":
        entity_id = er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{SERIAL}_paused")
        assert entity_id is not None
        await turn(hass, entity_id, "turn_on")
    await asyncio.sleep(0.2)
    await hass.async_block_till_done(wait_background_tasks=True)
    before = polls(aioclient_mock)
    await asyncio.sleep(0.2)
    assert polls(aioclient_mock) == before
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.usefixtures("socket_enabled", "fast")
async def test_poll_401_stops_and_reloads_once(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, receiver: asyncio.Queue[bytes], caplog: pytest.LogCaptureFixture
) -> None:
    """A token rejected on a poll stops the bridge and reloads once, into the auth-failed state."""
    entry = await load(hass, aioclient_mock)
    aioclient_mock.clear_requests()
    register_controller(aioclient_mock, LOCAL, root_status=401)
    reloading = asyncio.Event()
    schedule = hass.config_entries.async_schedule_reload

    def spy(entry_id: str) -> None:
        reloading.set()
        schedule(entry_id)

    with patch.object(hass.config_entries, "async_schedule_reload", side_effect=spy) as reload_spy:
        await send_ddp(entry.data[CONF_PORT], FRAME)
        assert await arrives(receiver) == FULL
        async with asyncio.timeout(2):
            await reloading.wait()
        await hass.async_block_till_done(wait_background_tasks=True)
        await asyncio.sleep(0.1)
        await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.state is ConfigEntryState.SETUP_ERROR
    # One poll's GET / and the reload's GET /; the select is never read.
    assert (reload_spy.call_count, calls(aioclient_mock, "GET", "/"), polls(aioclient_mock) - 2) == (1, 2, 0)
    assert [r.levelno for r in caplog.records if r.name.endswith("bridge")] == [logging.ERROR]
    with pytest.raises(TimeoutError):
        await arrives(receiver, 0.1)
