"""Stream WLED effects to Nanoleaf Essentials lights."""

import logging
import socket
from dataclasses import dataclass
from typing import Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_TOKEN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntry

from . import const  # module access: tests patch const.DEFAULT_PORT
from .bridge import Bridge
from .client import AuthError, ConnectError, NanoleafClient, NanoleafInfo
from .const import CONF_LED_COUNT, DOMAIN
from .entity import controller_id
from .issues import drop_model_notices, drop_short_issue, model_notice
from .layout import check_layout
from .models import UnsupportedDevice, model_status

_LOGGER = logging.getLogger(__name__)

PLATFORMS: Final = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.SWITCH]


@dataclass(frozen=True)
class LeafstreamRuntime:
    """What a loaded entry holds."""

    client: NanoleafClient
    led_count: int
    bridge: Bridge
    info: NanoleafInfo


type LeafstreamConfigEntry = ConfigEntry[LeafstreamRuntime]


async def async_setup_entry(hass: HomeAssistant, entry: LeafstreamConfigEntry) -> bool:
    """Set up Leafstream from a config entry."""
    client = NanoleafClient(async_get_clientsession(hass), entry.data[CONF_HOST], entry.data[CONF_TOKEN])
    # Fixed translated messages only: the aiohttp error text carries the token-bearing URL.
    try:
        info = await client.get_info()
        led_count = await client.get_length()
        status = model_status(info.model, led_count, has_panel_layout=info.has_panel_layout)
    except AuthError:
        raise ConfigEntryAuthFailed(translation_domain=DOMAIN, translation_key="invalid_auth") from None
    except ConnectError:
        raise ConfigEntryNotReady(translation_domain=DOMAIN, translation_key="cannot_connect") from None
    except UnsupportedDevice as err:
        if err.reason == "no_leds":
            raise ConfigEntryNotReady(translation_domain=DOMAIN, translation_key="no_leds") from None
        raise ConfigEntryError(translation_domain=DOMAIN, translation_key="unsupported_model") from None
    if entry.data.get(CONF_LED_COUNT) != led_count:
        # Keep the stored count, shown in diagnostics, in step with the controller.
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_LED_COUNT: led_count})
    check_layout(hass)
    model = info.model.strip()
    if status == "untested":
        _LOGGER.warning("Nanoleaf model %s has not been tested with leafstream", model)
    elif status == "unknown":
        _LOGGER.warning(
            "Nanoleaf model %s is not a known Essentials model; driving lights in LED order", model or "(not reported)"
        )
    bridge = Bridge(hass, entry, client, led_count)
    # Registered first: HA runs it after a failed setup too, closing a half-opened bridge.
    entry.async_on_unload(bridge.async_stop)
    try:
        await bridge.async_start()
    except socket.gaierror:
        raise ConfigEntryNotReady(translation_domain=DOMAIN, translation_key="cannot_resolve_host") from None
    except OSError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="sockets_unavailable",
            translation_placeholders={"port": str(const.DEFAULT_PORT)},
        ) from err
    entry.runtime_data = LeafstreamRuntime(client, led_count, bridge, info)
    # The restore lands inside this await, so the bridge stays paused until then.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if not bridge.pause_set:
        bridge.set_paused(False)  # no Paused switch was added, so nothing else would un-pause
    if status == "tested":
        drop_model_notices(hass, entry.entry_id)  # an ignored notice from an earlier model
    else:
        model_notice(hass, entry, model, status)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LeafstreamConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: LeafstreamConfigEntry) -> None:
    """Drop the entry's notices, ignored or not, and re-judge the LED layout."""
    drop_model_notices(hass, entry.entry_id)
    drop_short_issue(hass, entry.entry_id)
    check_layout(hass, removed=entry.entry_id)  # HA may still list the entry during this hook


async def async_remove_config_entry_device(hass: HomeAssistant, entry: LeafstreamConfigEntry, device: DeviceEntry) -> bool:
    """Allow deleting a device left under an older identifier, never the live one."""
    return (DOMAIN, controller_id(entry)) not in device.identifiers
