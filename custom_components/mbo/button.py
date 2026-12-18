"""Manual refresh joins any current request."""

import asyncio

from homeassistant.components.button import ButtonEntity

from .entity import Base


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        Refresh(entry.runtime_data, c) for c in entry.runtime_data.calendars.values()
    )


class Refresh(Base, ButtonEntity):
    def __init__(self, account, cal):
        super().__init__(account, cal, "refresh")
        self._attr_name = f"{self._attr_name} Jetzt neu lesen"

    async def async_press(self):
        if task := self.cal.start():
            await asyncio.shield(task)
