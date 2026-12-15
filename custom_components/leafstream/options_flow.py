"""The Configure screen: tuning that applies without removing the entry."""

import ipaddress
from dataclasses import asdict
from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigFlowResult, OptionsFlowWithReload
from homeassistant.const import CONF_PORT
from homeassistant.helpers.selector import NumberSelector, NumberSelectorConfig, NumberSelectorMode, TextSelector

from .const import CONF_GAMMA, CONF_LED_OFFSET, CONF_MAX_FPS, CONF_SOURCE_IP, CONF_TRANSITION, TRANSITION_MAX
from .flow_common import LED_OFFSET_FIELD
from .settings import Settings, clamp_led_offset, clamp_max_fps, clamp_transition

OPTIONS_SCHEMA = vol.Schema(
    {
        # No min or max here: a selector range would reject out-of-range values instead of clamping them.
        vol.Required(CONF_MAX_FPS): NumberSelector(NumberSelectorConfig(step=1, mode=NumberSelectorMode.BOX)),
        vol.Required(CONF_TRANSITION): NumberSelector(
            NumberSelectorConfig(min=0, max=TRANSITION_MAX, step=1, mode=NumberSelectorMode.BOX)
        ),
        vol.Optional(CONF_SOURCE_IP): TextSelector(),
        **LED_OFFSET_FIELD,
    }
)


class LeafstreamOptionsFlow(OptionsFlowWithReload):
    """Max FPS, transition, WLED source IP and LED offset; a change reloads the entry."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the form seeded from the merged settings, then store the clamped values."""
        errors: dict[str, str] = {}
        if user_input is not None:
            source_ip = str(user_input.get(CONF_SOURCE_IP, "")).strip()
            try:
                source_ip = str(ipaddress.IPv4Address(source_ip)) if source_ip else ""
            except ValueError:
                errors[CONF_SOURCE_IP] = "invalid_source_ip"
            if not errors:
                # Drop the source IP (rewritten below) and any port or gamma stored by an older version.
                kept = {k: v for k, v in self.config_entry.options.items() if k not in (CONF_SOURCE_IP, CONF_PORT, CONF_GAMMA)}
                return self.async_create_entry(
                    data={
                        **kept,
                        **({CONF_SOURCE_IP: source_ip} if source_ip else {}),
                        CONF_MAX_FPS: clamp_max_fps(user_input[CONF_MAX_FPS]),
                        CONF_TRANSITION: clamp_transition(user_input[CONF_TRANSITION]),
                        CONF_LED_OFFSET: clamp_led_offset(user_input[CONF_LED_OFFSET]),
                    }
                )
        suggested = user_input or {k: v for k, v in asdict(Settings.from_entry(self.config_entry)).items() if v is not None}
        schema = self.add_suggested_values_to_schema(OPTIONS_SCHEMA, suggested)
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
