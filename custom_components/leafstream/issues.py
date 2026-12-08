"""Repairs issues: no frames from WLED since this load, and an untested or unknown controller model."""

from datetime import datetime
from functools import partial
from typing import Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later

from .const import DOMAIN, NO_FRAMES_TIMEOUT

README_WLED_URL: Final = "https://github.com/funkadelic/ha-leafstream#wled-setup"
REPORT_MODEL_URL: Final = "https://github.com/funkadelic/ha-leafstream/issues/new?template=model_report.yml"


class NoFramesWatch:
    """One-shot per load: silence past the timeout raises the issue, the first frame clears it."""

    def __init__(self, hass: HomeAssistant, entry_id: str, port: int, source_ip: str | None) -> None:
        self._hass = hass
        self._issue_id = f"no_frames_{entry_id}"
        self._port = port
        self._source_ip = source_ip
        self._cancel: CALLBACK_TYPE | None = None
        self._seen = False

    def start(self) -> None:
        """Arm the check; nothing is persisted, so a reload starts it over."""
        self._cancel = async_call_later(self._hass, NO_FRAMES_TIMEOUT, self._raise)

    def frame(self) -> None:
        """A frame arrived: cancel the check and clear the issue, once."""
        if self._seen:
            return
        self._seen = True
        self.stop()

    def stop(self) -> None:
        """Cancel any pending check and delete the issue."""
        if self._cancel is not None:
            self._cancel()
            self._cancel = None
        ir.async_delete_issue(self._hass, DOMAIN, self._issue_id)

    @callback
    def _raise(self, _now: datetime) -> None:
        self._cancel = None
        # No config_entry_id: the declared HA floor lacks it, so stop() deletes explicitly.
        ir.async_create_issue(
            self._hass,
            DOMAIN,
            self._issue_id,
            is_fixable=False,
            is_persistent=False,
            learn_more_url=README_WLED_URL,
            severity=ir.IssueSeverity.WARNING,
            translation_key="no_frames_filtered" if self._source_ip else "no_frames",
            translation_placeholders={"port": str(self._port), "source_ip": self._source_ip or ""},
        )


def model_notice(hass: HomeAssistant, entry: ConfigEntry, model: str, status: str) -> None:
    """Ask the user to check and report an untested or unknown model; the notice goes when the entry unloads."""
    issue_id = f"model_{entry.entry_id}"
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        is_persistent=False,
        learn_more_url=REPORT_MODEL_URL,
        severity=ir.IssueSeverity.WARNING,
        translation_key=f"{status}_model",  # untested or unknown
        translation_placeholders={"model": model},
    )
    entry.async_on_unload(partial(ir.async_delete_issue, hass, DOMAIN, issue_id))
