"""Volatile opt-in for one hour at most."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory

from .entity import Base


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Content(entry.runtime_data)])


class Content(Base, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, a):
        super().__init__(a, None, "content")
        self._attr_name = f"{self._attr_name} Termininhalte im Diagnoseprotokoll zeigen"

    @property
    def is_on(self):
        return self.account.verbose()

    async def async_turn_on(self, **kwargs):
        self.account.set_verbose(True)

    async def async_turn_off(self, **kwargs):
        self.account.set_verbose(False)
