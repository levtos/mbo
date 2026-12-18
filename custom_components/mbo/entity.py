"""Common account subscription."""

from homeassistant.helpers.entity import Entity


class Base(Entity):
    _attr_should_poll = False

    def __init__(self, account, cal, kind):
        self.account, self.cal = account, cal
        suffix = f"_{cal.key}" if cal else ""
        self._attr_unique_id = f"{account.entry.entry_id}{suffix}_{kind}"
        self._attr_name = "MBO" + (" " + cal.settings["name"] if cal else "")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.account.listeners.add(self.async_write_ha_state)
        self.async_on_remove(
            lambda: self.account.listeners.discard(self.async_write_ha_state)
        )
