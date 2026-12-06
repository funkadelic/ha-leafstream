"""The Configure screen: tuning that applies without removing the entry."""

from dataclasses import asdict
from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigFlowResult, OptionsFlowWithReload
from homeassistant.const import CONF_PORT
from homeassistant.helpers.selector import NumberSelector, NumberSelectorConfig, NumberSelectorMode

from .const import CONF_MAX_FPS, CONF_TRANSITION, TRANSITION_MAX
from .settings import Settings, clamp_max_fps, clamp_transition

OPTIONS_SCHEMA = vol.Schema(
    {
        # No min or max here: a selector range would reject out-of-range values instead of clamping them.
        vol.Required(CONF_MAX_FPS): NumberSelector(NumberSelectorConfig(step=1, mode=NumberSelectorMode.BOX)),
        vol.Required(CONF_PORT): NumberSelector(NumberSelectorConfig(min=1, max=65535, step=1, mode=NumberSelectorMode.BOX)),
        vol.Required(CONF_TRANSITION): NumberSelector(
            NumberSelectorConfig(min=0, max=TRANSITION_MAX, step=1, mode=NumberSelectorMode.BOX)
        ),
    }
)


class LeafstreamOptionsFlow(OptionsFlowWithReload):
    """Max FPS, DDP port and transition; a change reloads the entry."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the form seeded from the merged settings, then store the clamped values."""
        if user_input is not None:
            return self.async_create_entry(
                data={
                    **self.config_entry.options,
                    CONF_MAX_FPS: clamp_max_fps(user_input[CONF_MAX_FPS]),
                    CONF_PORT: int(user_input[CONF_PORT]),
                    CONF_TRANSITION: clamp_transition(user_input[CONF_TRANSITION]),
                }
            )
        schema = self.add_suggested_values_to_schema(OPTIONS_SCHEMA, asdict(Settings.from_entry(self.config_entry)))
        return self.async_show_form(step_id="init", data_schema=schema)
