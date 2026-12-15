"""Helpers and schemas the config and options flows share."""

from typing import Final

import probatio as vol
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .client import AuthError, ConnectError, NanoleafClient, NanoleafInfo
from .const import CONF_LED_COUNT, CONF_LED_OFFSET, CONF_MAX_FPS, DEFAULT_MAX_FPS, DOMAIN
from .models import UnsupportedDevice, model_status
from .udp import open_listener

CORE_DOMAIN: Final = "nanoleaf"

HOST_SCHEMA = vol.Schema({vol.Required(CONF_HOST): TextSelector()})
TOKEN_SCHEMA = vol.Schema({vol.Required(CONF_TOKEN): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))})
RECONFIGURE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): TextSelector(),
        vol.Optional(CONF_TOKEN): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
    }
)
SETTINGS_SCHEMA = vol.Schema(
    {
        # No min or max here: a selector range would reject out-of-range values instead of clamping them.
        vol.Required(CONF_MAX_FPS, default=DEFAULT_MAX_FPS): NumberSelector(
            NumberSelectorConfig(step=1, mode=NumberSelectorMode.BOX)
        ),
    }
)
# No min or max: out-of-range offsets are clamped on save, not refused.
LED_OFFSET_FIELD: Final = {
    vol.Required(CONF_LED_OFFSET, default=0): NumberSelector(NumberSelectorConfig(step=1, mode=NumberSelectorMode.BOX))
}


def settings_form(hass: HomeAssistant) -> tuple[vol.Schema, dict[str, int]]:
    """The settings schema, plus the LED offset prefill once another entry exists."""
    entries = hass.config_entries.async_entries(DOMAIN)
    if not entries:
        return SETTINGS_SCHEMA, {}
    # Disabled and failed entries keep their slot on the WLED string; no controller is asked.
    return SETTINGS_SCHEMA.extend(LED_OFFSET_FIELD), {CONF_LED_OFFSET: sum(e.data.get(CONF_LED_COUNT, 0) for e in entries)}


class ProbeError(Exception):
    """A probe failure, carrying the flow error key."""

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


def bare_host(raw: str) -> str | None:
    """The host without IPv6 brackets, or None if it is empty or carries a scheme, path, port or stray bracket."""
    host = raw.strip()
    bracketed = host.startswith("[")
    if bracketed and host.endswith("]"):
        host = host[1:-1]
    # IPv6 literals have two or more colons, so exactly one means a port.
    if not host or "[" in host or "]" in host or "/" in host or host.count(":") == 1:
        return None
    return host


async def probe(hass: HomeAssistant, host: str, token: str) -> tuple[NanoleafInfo, int]:
    """Ask the controller who it is and how many LEDs it has; a panel model raises UnsupportedDevice."""
    client = NanoleafClient(async_get_clientsession(hass), host, token)
    try:
        info = await client.get_info()
        led_count = await client.get_length()
        model_status(info.model, led_count, has_panel_layout=info.has_panel_layout)
    except UnsupportedDevice as err:
        if err.reason != "no_leds":
            raise
        raise ProbeError("no_leds") from None
    except AuthError:
        raise ProbeError("invalid_auth") from None
    except ConnectError:
        raise ProbeError("cannot_connect") from None
    return info, led_count


def core_token_for(hass: HomeAssistant, host: str) -> str | None:
    """The core Nanoleaf integration's token for this exact host, if it holds one."""
    for entry in hass.config_entries.async_entries(CORE_DOMAIN):
        token = entry.data.get(CONF_TOKEN)
        if entry.data.get(CONF_HOST) == host and isinstance(token, str) and token:
            return token
    return None


async def port_free(port: int) -> bool:
    """Whether the UDP port can be bound right now; the probe socket is closed at once."""
    try:
        listener = await open_listener(port, lambda data, addr: None)
    except OSError:
        return False
    await listener.close()
    return True
