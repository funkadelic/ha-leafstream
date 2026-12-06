"""The Configure screen: tuning that applies without removing the entry."""

import ipaddress
from dataclasses import asdict
from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigEntryState, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.const import CONF_PORT
from homeassistant.helpers.selector import NumberSelector, NumberSelectorConfig, NumberSelectorMode, TextSelector

from .const import CONF_GAMMA, CONF_MAX_FPS, CONF_SOURCE_IP, CONF_TRANSITION, GAMMA_MAX, GAMMA_MIN, TRANSITION_MAX
from .flow_common import port_free
from .settings import Settings, clamp_max_fps, clamp_transition

OPTIONS_SCHEMA = vol.Schema(
    {
        # No min or max here: a selector range would reject out-of-range values instead of clamping them.
        vol.Required(CONF_MAX_FPS): NumberSelector(NumberSelectorConfig(step=1, mode=NumberSelectorMode.BOX)),
        vol.Required(CONF_PORT): NumberSelector(NumberSelectorConfig(min=1, max=65535, step=1, mode=NumberSelectorMode.BOX)),
        vol.Required(CONF_TRANSITION): NumberSelector(
            NumberSelectorConfig(min=0, max=TRANSITION_MAX, step=1, mode=NumberSelectorMode.BOX)
        ),
        vol.Required(CONF_GAMMA): NumberSelector(
            NumberSelectorConfig(min=GAMMA_MIN, max=GAMMA_MAX, step=0.1, mode=NumberSelectorMode.BOX)
        ),
        vol.Optional(CONF_SOURCE_IP): TextSelector(),
    }
)


class LeafstreamOptionsFlow(OptionsFlowWithReload):
    """Max FPS, DDP port, transition, WLED source IP and gamma; a change reloads the entry."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the form seeded from the merged settings, then store the clamped values."""
        errors: dict[str, str] = {}
        if user_input is not None:
            port = int(user_input[CONF_PORT])
            source_ip = str(user_input.get(CONF_SOURCE_IP, "")).strip()
            try:
                source_ip = str(ipaddress.IPv4Address(source_ip)) if source_ip else ""
            except ValueError:
                errors[CONF_SOURCE_IP] = "invalid_source_ip"
            # A loaded bridge holds its own port, so only a new port, or any port of an unloaded entry, is probed.
            held = self.config_entry.state is ConfigEntryState.LOADED and port == Settings.from_entry(self.config_entry).port
            if not held and not await port_free(port):
                errors[CONF_PORT] = "port_in_use"
            if not errors:
                kept = {k: v for k, v in self.config_entry.options.items() if k != CONF_SOURCE_IP}
                return self.async_create_entry(
                    data={
                        **kept,
                        **({CONF_SOURCE_IP: source_ip} if source_ip else {}),
                        CONF_MAX_FPS: clamp_max_fps(user_input[CONF_MAX_FPS]),
                        CONF_PORT: port,
                        CONF_TRANSITION: clamp_transition(user_input[CONF_TRANSITION]),
                        CONF_GAMMA: round(float(user_input[CONF_GAMMA]), 1),
                    }
                )
        suggested = user_input or {k: v for k, v in asdict(Settings.from_entry(self.config_entry)).items() if v is not None}
        schema = self.add_suggested_values_to_schema(OPTIONS_SCHEMA, suggested)
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
