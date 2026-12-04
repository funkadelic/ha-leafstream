"""Stream WLED effects to Nanoleaf Essentials lights."""

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import NanoleafClient
from .mapping import Mapper, select_mapper


@dataclass(frozen=True)
class LeafstreamRuntime:
    """What a loaded entry holds."""

    client: NanoleafClient
    mapper: Mapper


type LeafstreamConfigEntry = ConfigEntry[LeafstreamRuntime]


async def async_setup_entry(hass: HomeAssistant, entry: LeafstreamConfigEntry) -> bool:
    """Set up Leafstream from a config entry."""
    client = NanoleafClient(async_get_clientsession(hass), entry.data[CONF_HOST], entry.data[CONF_TOKEN])
    info = await client.get_info()
    selection = select_mapper(info.model, await client.get_length(), has_panel_layout=info.has_panel_layout)
    entry.runtime_data = LeafstreamRuntime(client, selection.mapper)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LeafstreamConfigEntry) -> bool:
    """Unload a config entry."""
    return True
