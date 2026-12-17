"""Repairs issues: no frames from WLED, frames short of the entry's range, and an untested or unknown controller model."""

from datetime import datetime
from functools import partial
from typing import Final, Literal

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later

from . import const  # module access: tests patch const.DEFAULT_PORT
from .const import DOMAIN, NO_FRAMES_TIMEOUT, SHORT_FRAMES_TIMEOUT

README_WLED_URL: Final = "https://github.com/funkadelic/ha-leafstream#wled-setup"
REPORT_MODEL_URL: Final = "https://github.com/funkadelic/ha-leafstream/issues/new?template=model_report.yml"


class NoFramesWatch:
    """One-shot per load: silence past the timeout raises the issue, the first frame clears it."""

    def __init__(self, hass: HomeAssistant, entry_id: str, source_ip: str | None) -> None:
        self._hass = hass
        self._issue_id = f"no_frames_{entry_id}"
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
            translation_placeholders={"port": str(const.DEFAULT_PORT), "source_ip": self._source_ip or ""},
        )


def _short_id(entry_id: str) -> str:
    return f"range_short_{entry_id}"


def drop_short_issue(hass: HomeAssistant, entry_id: str) -> None:
    """Delete the entry's short-frame issue, ignored or not."""
    ir.async_delete_issue(hass, DOMAIN, _short_id(entry_id))


class ShortFrameWatch:
    """Frames short of the entry's range for a whole window raise the issue; a full frame clears it."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, offset: int, count: int) -> None:
        self._hass = hass
        self._issue_id = _short_id(entry.entry_id)
        self._name = entry.title
        self._offset = offset
        self._end = offset + count
        self._cancel: CALLBACK_TYPE | None = None
        self._shown: int | None = None  # the WLED count the open issue shows
        self._open = True  # an issue may exist; true at load since an ignored one can outlive a reload
        self.wled_leds = 0  # last pushed WLED LED count; diagnostics read it

    def push(self, wled_leds: int) -> None:
        """One frame's WLED LED count: arm the window when short, clear on a full frame."""
        self.wled_leds = wled_leds
        if wled_leds >= self._end:
            self._clear()
        elif self._cancel is None and wled_leds != self._shown:
            self._cancel = async_call_later(self._hass, SHORT_FRAMES_TIMEOUT, self._raise)

    def idle(self) -> None:
        """WLED went quiet: drop any pending window, keep an open issue."""
        if self._cancel is not None:
            self._cancel()
            self._cancel = None

    def stop(self) -> None:
        """Cancel any pending window and delete the issue, unless ignored."""
        self.idle()
        _drop_unless_ignored(self._hass, self._issue_id)

    def _clear(self) -> None:
        self.idle()
        if self._open:
            ir.async_delete_issue(self._hass, DOMAIN, self._issue_id)
            self._open = False
            self._shown = None

    @callback
    def _raise(self, _now: datetime) -> None:
        self._cancel = None
        self._shown = self.wled_leds
        self._open = True
        ir.async_create_issue(
            self._hass,
            DOMAIN,
            self._issue_id,
            is_fixable=False,
            is_persistent=False,
            learn_more_url=README_WLED_URL,
            severity=ir.IssueSeverity.WARNING,
            translation_key="range_short_missed" if self.wled_leds <= self._offset else "range_short_partial",
            translation_placeholders={
                "name": self._name,
                "wled_leds": str(self.wled_leds),
                "range_end": str(self._end),
                "offset": str(self._offset),
                "missing": str(self._end - max(self.wled_leds, self._offset)),
            },
        )


def drop_model_notices(hass: HomeAssistant, entry_id: str, keep: str | None = None) -> None:
    """Delete the entry's model notices, ignored or not, except keep."""
    prefix = f"model_{entry_id}_"
    for domain, issue_id in list(ir.async_get(hass).issues):
        if domain == DOMAIN and issue_id.startswith(prefix) and issue_id != keep:
            ir.async_delete_issue(hass, DOMAIN, issue_id)


def model_notice(hass: HomeAssistant, entry: ConfigEntry, model: str, status: Literal["untested", "unknown"]) -> None:
    """Ask the user to check and report the model; one notice per model, so an ignore does not hide a new model."""
    issue_id = f"model_{entry.entry_id}_{model}"
    drop_model_notices(hass, entry.entry_id, keep=issue_id)
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        is_persistent=False,
        learn_more_url=REPORT_MODEL_URL,
        severity=ir.IssueSeverity.WARNING,
        translation_key=f"{status}_model" if model else "unnamed_model",
        translation_placeholders={"model": model} if model else None,
    )
    entry.async_on_unload(partial(_drop_unless_ignored, hass, issue_id))


def _drop_unless_ignored(hass: HomeAssistant, issue_id: str) -> None:
    """Deleting an ignored issue would forget the ignore, so the next setup would show it again."""
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    if issue is not None and issue.dismissed_version is None:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
