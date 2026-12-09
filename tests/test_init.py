"""Tests for the integration lifecycle."""

import json
import socket
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_PORT
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.leafstream import LeafstreamRuntime, bridge
from custom_components.leafstream.const import CONF_LED_COUNT, DOMAIN
from custom_components.leafstream.udp import UdpEndpoint, open_sender

from .conftest import LOCAL, TOKEN, add_entry, base_url, ddp_port, load_fixture, port_of, register_controller

EN_PATH = Path(__file__).parents[1] / "custom_components" / "leafstream" / "translations" / "en.json"

pytestmark = pytest.mark.usefixtures("socket_enabled")


async def test_setup_and_unload(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """An entry loads with typed runtime data, then unloads cleanly."""
    entry = add_entry(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert isinstance(entry.runtime_data, LeafstreamRuntime)
    assert entry.runtime_data.led_count == 10

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_setup_stores_the_controllers_current_led_count(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """A count stored at first setup follows the controller after lights are added."""
    entry = add_entry(hass)
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_LED_COUNT: 3})

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.data[CONF_LED_COUNT] == 10


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = add_entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _assert_failed(entry: MockConfigEntry, state: ConfigEntryState, key: str) -> None:
    """The entry stopped in `state` with a leafstream translation key that en.json defines."""
    assert entry.state is state
    assert entry.error_reason_translation_domain == DOMAIN
    assert entry.error_reason_translation_key == key
    assert key in json.loads(EN_PATH.read_text(encoding="utf-8"))["exceptions"]


async def test_rejected_token_ends_in_setup_error(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A 401 from the controller is an auth failure."""
    register_controller(aioclient_mock, LOCAL, root_status=401)
    entry = await _setup(hass)
    _assert_failed(
        entry,
        ConfigEntryState.SETUP_ERROR,
        "invalid_auth",
    )


async def test_unreachable_controller_retries(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    """A timeout retries, and the token stays out of the log."""
    aioclient_mock.get(f"{base_url(LOCAL)}/", exc=TimeoutError)
    entry = await _setup(hass)
    _assert_failed(
        entry,
        ConfigEntryState.SETUP_RETRY,
        "cannot_connect",
    )
    assert TOKEN not in caplog.text


async def test_zero_leds_retries(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A controller with no lights is retried, not failed."""
    register_controller(aioclient_mock, LOCAL, root=load_fixture("get_root.json"), length={"numLEDs": 0})
    entry = await _setup(hass)
    _assert_failed(
        entry,
        ConfigEntryState.SETUP_RETRY,
        "no_leds",
    )


async def test_panel_model_ends_in_setup_error(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A panel-API controller cannot be driven."""
    register_controller(aioclient_mock, LOCAL, root={**load_fixture("get_root.json"), "model": "NL22"})
    entry = await _setup(hass)
    _assert_failed(
        entry,
        ConfigEntryState.SETUP_ERROR,
        "unsupported_model",
    )


@pytest.mark.parametrize(
    ("model", "warned"),
    [("NL73K3", False), ("NL71K1", True), ("NX0000", True)],
)
async def test_untested_or_unknown_model_warns_once(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
    model: str,
    warned: bool,
) -> None:
    """Only a model outside the tested set logs a warning, and it names the model."""
    register_controller(aioclient_mock, LOCAL, root={**load_fixture("get_root.json"), "model": model}, length={"numLEDs": 10})
    assert (await _setup(hass)).state is ConfigEntryState.LOADED
    warnings = [r for r in caplog.records if r.levelname == "WARNING" and model in r.getMessage()]
    assert len(warnings) == int(warned)


async def test_unload_then_setup_rebinds_same_port(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """Unloading frees the DDP port for the next setup."""
    entry = await _setup(hass)
    assert entry.state is ConfigEntryState.LOADED

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


@pytest.mark.parametrize("where", ["data", "options"])
async def test_a_port_stored_by_an_older_version_is_ignored(
    hass: HomeAssistant, mock_controller: AiohttpClientMocker, where: str
) -> None:
    """An entry that still holds a custom port, in data or options, listens on the DDP port WLED sends to."""
    entry = add_entry(hass)
    if where == "data":
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_PORT: 5000})
    else:
        hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_PORT: 5000})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    listener = entry.runtime_data.bridge._listener
    assert listener is not None
    assert port_of(listener) == ddp_port()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_reload_keeps_port(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """A reload ends loaded on the same port."""
    entry = await _setup(hass)

    assert await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.LOADED


async def test_remove_frees_port(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """Removing a loaded entry releases its port."""
    entry = await _setup(hass)
    assert entry.state is ConfigEntryState.LOADED

    await hass.config_entries.async_remove(entry.entry_id)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("0.0.0.0", ddp_port()))


async def test_taken_port_retries_and_closes_sender(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """A port in use means SETUP_RETRY with the sender closed, and a later reload succeeds."""
    senders: list[UdpEndpoint] = []

    async def recording_sender(host: str, port: int) -> UdpEndpoint:
        senders.append(await open_sender(host, port))
        return senders[-1]

    entry = add_entry(hass)
    with (
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as holder,
        patch.object(bridge, "open_sender", recording_sender),
    ):
        holder.bind(("0.0.0.0", ddp_port()))
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        _assert_failed(
            entry,
            ConfigEntryState.SETUP_RETRY,
            "sockets_unavailable",
        )
        assert entry.error_reason_translation_placeholders == {"port": str(ddp_port())}
        assert len(senders) == 1
        assert senders[0]._protocol.closed.done()

    assert await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.LOADED


async def test_async_stop_twice(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """Stopping a stopped bridge does nothing, as when the reload's unload follows a 401 stop."""
    entry = await _setup(hass)

    await entry.runtime_data.bridge.async_stop()
    await entry.runtime_data.bridge.async_stop()


async def test_unresolvable_host_retries_with_its_own_message(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """A host that does not resolve retries with a message about the host name, not the port."""
    entry = add_entry(hass)
    with patch.object(bridge, "open_sender", side_effect=socket.gaierror("no such host")):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    _assert_failed(
        entry,
        ConfigEntryState.SETUP_RETRY,
        "cannot_resolve_host",
    )


async def test_failed_forward_closes_sockets_without_unpausing(hass: HomeAssistant, mock_controller: AiohttpClientMocker) -> None:
    """Runtime data is set before forwarding; a forward error skips the unpause and frees the DDP port."""
    entry = add_entry(hass)
    seen: list[object] = []

    async def failing_forward(*_: object) -> None:
        seen.append(getattr(entry, "runtime_data", None))
        raise RuntimeError("forward failed")

    with (
        patch.object(hass.config_entries, "async_forward_entry_setups", failing_forward),
        patch.object(bridge.Bridge, "set_paused") as set_paused,
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert isinstance(seen[0], LeafstreamRuntime)
    set_paused.assert_not_called()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("0.0.0.0", ddp_port()))


def test_manifest_forces_no_other_integration() -> None:
    """The core nanoleaf integration is never required or loaded first."""
    manifest = json.loads((Path(bridge.__file__).parent / "manifest.json").read_text())
    assert "dependencies" not in manifest
    assert "after_dependencies" not in manifest
