"""The Paused switch."""

from typing import TYPE_CHECKING, Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import LeafstreamEntity

if TYPE_CHECKING:
    from . import LeafstreamConfigEntry

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: LeafstreamConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the Paused switch."""
    async_add_entities([PauseSwitch(entry)])


class PauseSwitch(LeafstreamEntity, SwitchEntity, RestoreEntity):
    """While on, WLED frames are held and the controller is left alone."""

    def __init__(self, entry: LeafstreamConfigEntry) -> None:
        super().__init__(entry, "paused")

    @property
    def available(self) -> bool:
        """Always: pausing is a local setting that must work while the controller is down."""
        return True

    async def async_added_to_hass(self) -> None:
        """Restore the pause; only a stored `on` pauses."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self._set(last is not None and last.state == STATE_ON, write=False)

    async def async_will_remove_from_hass(self) -> None:
        """Un-pause when the switch is disabled while on."""
        # Disabling the switch does not reload the entry; disabling the entry unloads it anyway.
        disabled_by = self.registry_entry.disabled_by if self.registry_entry else None
        if self.is_on and disabled_by not in (None, er.RegistryEntryDisabler.CONFIG_ENTRY):
            self._bridge.set_paused(False)

    async def async_removed_from_registry(self) -> None:
        """Un-pause when the switch is deleted while on; HA clears registry_entry before the removal above."""
        if self.is_on:
            self._bridge.set_paused(False)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Pause."""
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Resume."""
        self._set(False)

    def _set(self, paused: bool, *, write: bool = True) -> None:
        self._bridge.set_paused(paused)
        self._attr_is_on = paused
        if write:
            self.async_write_ha_state()
