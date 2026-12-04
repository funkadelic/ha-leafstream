"""Config flow for the Leafstream integration."""

from homeassistant.config_entries import ConfigFlow

from .const import DOMAIN


class LeafstreamConfigFlow(ConfigFlow, domain=DOMAIN):
    """Placeholder flow: Home Assistant needs the platform to load an entry."""

    VERSION = 1
