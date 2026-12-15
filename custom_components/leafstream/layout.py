"""Judge every entry's LED range for overlaps and gaps, and raise one Repairs issue for the layout."""

import hashlib
from collections import defaultdict
from collections.abc import Iterable
from itertools import pairwise
from typing import Final

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import CONF_LED_COUNT, DOMAIN
from .settings import Settings

README_LAYOUT_URL: Final = "https://github.com/funkadelic/ha-leafstream#more-than-one-controller"
_PREFIX: Final = "layout_"


def layout_fault(spans: Iterable[tuple[int, int]]) -> bool:
    """True when sorted (start, end) spans, end exclusive, overlap or leave a gap."""
    return any(start != end for (_, end), (start, _) in pairwise(sorted(spans)))


def check_layout(hass: HomeAssistant, removed: str | None = None) -> None:
    """Sync the layout issue with the stored ranges, judged per WLED source IP; the removed entry id is left out."""
    groups = defaultdict(list)
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.entry_id != removed and (count := entry.data.get(CONF_LED_COUNT)):
            settings = Settings.from_entry(entry)
            offset = settings.led_offset
            groups[settings.source_ip].append((offset, offset + count, entry.title, entry.entry_id))
    faulty = [group for group in groups.values() if layout_fault((start, end) for start, end, _, _ in group)]
    ranges = [span for group in faulty for span in group]
    keep = None
    if ranges:
        key = repr(sorted((entry_id, start, end - start) for start, end, _, entry_id in ranges))
        keep = f"{_PREFIX}{hashlib.sha256(key.encode()).hexdigest()[:8]}"
    for domain, issue_id in list(ir.async_get(hass).issues):
        if domain == DOMAIN and issue_id.startswith(_PREFIX) and issue_id != keep:
            ir.async_delete_issue(hass, DOMAIN, issue_id)
    if keep is not None:
        lines = [f"- {title}: {start}-{end - 1}" for start, end, title, _ in sorted(ranges)]
        # No config_entry_id: the declared HA floor lacks it. Unload never deletes this, so an Ignore survives.
        ir.async_create_issue(
            hass,
            DOMAIN,
            keep,
            is_fixable=False,
            is_persistent=False,
            learn_more_url=README_LAYOUT_URL,
            severity=ir.IssueSeverity.WARNING,
            translation_key="layout",
            translation_placeholders={"ranges": "\n".join(lines)},
        )
