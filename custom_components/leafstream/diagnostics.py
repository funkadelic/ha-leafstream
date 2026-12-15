"""Diagnostics download: entry settings and bridge state, with the token and network addresses removed."""

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant

from . import LeafstreamConfigEntry
from .bridge import Mode
from .const import CONF_SOURCE_IP
from .settings import Settings

# The file gets attached to public issues, so the serial (the unique id) goes too.
TO_REDACT = {CONF_TOKEN, CONF_HOST, CONF_SOURCE_IP, "unique_id"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: LeafstreamConfigEntry) -> dict[str, Any]:
    """Entry data and options always; bridge state only once setup finished."""
    payload: dict[str, Any] = {
        "entry": {"data": dict(entry.data), "options": dict(entry.options), "unique_id": entry.unique_id},
    }
    if entry.state is ConfigEntryState.LOADED:
        runtime = entry.runtime_data
        bridge = runtime.bridge
        payload["bridge"] = {
            "available": bridge.status.available,
            "streaming": bridge.streaming,
            "receiving": bridge.receiving,
            "paused": bridge.mode is Mode.PAUSED,
            "yielded": bridge.mode is Mode.YIELDED,
            "led_count": runtime.led_count,
            "led_offset": Settings.from_entry(entry).led_offset,
            "wled_led_count": bridge.short_frames.wled_leds,
            "max_fps": Settings.from_entry(entry).max_fps,
            "frames_sent": bridge.frames_sent,
            "foreign_dropped": bridge.foreign_dropped,
            "errors": bridge.error_counts(),
        }
    return async_redact_data(payload, TO_REDACT)
