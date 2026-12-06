"""Config flow for the Leafstream integration."""

from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .client import AuthError, ConnectError, NanoleafClient
from .const import (
    CONF_LED_COUNT,
    CONF_MAPPER,
    CONF_MAX_FPS,
    CONF_MODEL,
    CONF_TRANSITION,
    DEFAULT_MAX_FPS,
    DEFAULT_PORT,
    DEFAULT_TRANSITION,
    DOMAIN,
    MAX_FPS_MAX,
    MAX_FPS_MIN,
)
from .mapping import MAPPER_INDEX, UnsupportedDevice, select_mapper
from .options_flow import LeafstreamOptionsFlow

STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): TextSelector(),
        vol.Required(CONF_TOKEN): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
        vol.Required(CONF_PORT, default=DEFAULT_PORT): NumberSelector(
            NumberSelectorConfig(min=1, max=65535, step=1, mode=NumberSelectorMode.BOX)
        ),
        # No min or max here: a selector range would reject out-of-range values instead of clamping them.
        vol.Required(CONF_MAX_FPS, default=DEFAULT_MAX_FPS): NumberSelector(
            NumberSelectorConfig(step=1, mode=NumberSelectorMode.BOX)
        ),
    }
)


def _bare_host(raw: str) -> str | None:
    """The host without IPv6 brackets, or None if it carries a scheme, path, port or stray bracket."""
    host = raw.strip()
    bracketed = host.startswith("[")
    if bracketed and host.endswith("]"):
        host = host[1:-1]
    # IPv6 literals have two or more colons, so exactly one means a port.
    if (bracketed and host.startswith("[")) or "/" in host or host.count(":") == 1:
        return None
    return host


class LeafstreamConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a Nanoleaf controller."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> LeafstreamOptionsFlow:
        """The Configure screen for an entry."""
        return LeafstreamOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Validate the token against the controller, then create the entry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = _bare_host(user_input[CONF_HOST])
            if host is None:
                errors["base"] = "invalid_host"
                return self._show_form(user_input, errors)
            client = NanoleafClient(async_get_clientsession(self.hass), host, user_input[CONF_TOKEN])
            try:
                info = await client.get_info()
                led_count = await client.get_length()
                select_mapper(info.model, led_count, has_panel_layout=info.has_panel_layout)
            except UnsupportedDevice as err:
                if err.reason != "no_leds":
                    return self.async_abort(reason=err.reason, description_placeholders={"model": err.model})
                errors["base"] = "no_leds"
            except AuthError:
                errors["base"] = "invalid_auth"
            except ConnectError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(info.serial or host)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=info.name or host,
                    data={
                        CONF_HOST: host,
                        CONF_TOKEN: user_input[CONF_TOKEN],
                        CONF_PORT: int(user_input[CONF_PORT]),
                        CONF_MAX_FPS: min(max(int(user_input[CONF_MAX_FPS]), MAX_FPS_MIN), MAX_FPS_MAX),
                        CONF_LED_COUNT: led_count,
                        CONF_MODEL: info.model,
                        CONF_MAPPER: MAPPER_INDEX,
                        CONF_TRANSITION: DEFAULT_TRANSITION,
                    },
                )
        return self._show_form(user_input, errors)

    def _show_form(self, user_input: dict[str, Any] | None, errors: dict[str, str]) -> ConfigFlowResult:
        schema = self.add_suggested_values_to_schema(STEP_USER_SCHEMA, user_input)
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)
