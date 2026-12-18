"""Read-only HA calendar entities."""

from datetime import UTC

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.exceptions import HomeAssistantError

from .dav import Failure
from .entity import Base
from .models import instant


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        MboCalendar(entry.runtime_data, c)
        for c in entry.runtime_data.calendars.values()
    )


def convert(e):
    start, end = e.times()
    return CalendarEvent(start=start, end=end, summary=e.summary, location=e.location)


class MboCalendar(Base, CalendarEntity):
    def __init__(self, account, cal):
        super().__init__(account, cal, "calendar")

    @property
    def available(self):
        return self.cal.state() not in ("stale", "unavailable")

    @property
    def event(self):
        if not self.available:
            return None
        now = self.account.clock()
        for e in self.cal.snapshot.events:
            if instant(e.times()[1], self.cal.zone) > now:
                return convert(e)
        return None

    async def async_get_events(self, hass, start_date, end_date):
        state = self.cal.state()
        if state in ("stale", "unavailable"):
            raise HomeAssistantError(state)
        try:
            events = self.cal.snapshot.read(
                self.account.clock(),
                start_date.astimezone(UTC),
                end_date.astimezone(UTC),
                self.cal.zone,
            )
        except Failure as exc:
            raise HomeAssistantError(exc.code) from None
        result = [convert(e) for e in events]
        if self.account.clock() >= self.cal.snapshot.valid_until:
            raise HomeAssistantError("stale")
        return result
