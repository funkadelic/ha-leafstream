"""Stream WLED effects to Nanoleaf Essentials lights."""

import logging
import socket
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .bridge import Bridge
from .client import AuthError, ConnectError, NanoleafClient
from .mapping import Mapper, UnsupportedDevice, select_mapper

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class LeafstreamRuntime:
    """What a loaded entry holds."""

    client: NanoleafClient
    mapper: Mapper
    bridge: Bridge


type LeafstreamConfigEntry = ConfigEntry[LeafstreamRuntime]


async def async_setup_entry(hass: HomeAssistant, entry: LeafstreamConfigEntry) -> bool:
    """Set up Leafstream from a config entry."""
    client = NanoleafClient(async_get_clientsession(hass), entry.data[CONF_HOST], entry.data[CONF_TOKEN])
    # Fixed messages only: the aiohttp error text carries the token-bearing URL.
    try:
        info = await client.get_info()
        selection = select_mapper(info.model, await client.get_length(), has_panel_layout=info.has_panel_layout)
    except AuthError:
        raise ConfigEntryAuthFailed("controller rejected the token") from None
    except ConnectError:
        raise ConfigEntryNotReady("controller unreachable") from None
    except UnsupportedDevice as err:
        if err.reason == "no_leds":
            raise ConfigEntryNotReady("controller reports no lights") from None
        raise ConfigEntryError("controller model is not supported") from None
    if selection.status == "untested":
        _LOGGER.warning("Nanoleaf model %s has not been tested with leafstream", info.model)
    elif selection.status == "unknown":
        _LOGGER.warning("Nanoleaf model %s is not a known Essentials model; using the index mapper", info.model)
    bridge = Bridge(hass, entry, client, selection.mapper)
    # Registered first: HA runs it after a failed setup too, closing a half-opened bridge.
    entry.async_on_unload(bridge.async_stop)
    try:
        await bridge.async_start()
    except socket.gaierror:
        raise ConfigEntryNotReady("cannot resolve the controller host") from None
    except OSError as err:
        raise ConfigEntryNotReady(f"cannot open the UDP sockets (DDP port {entry.data[CONF_PORT]})") from err
    entry.runtime_data = LeafstreamRuntime(client, selection.mapper, bridge)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LeafstreamConfigEntry) -> bool:
    """Unload a config entry."""
    return True
