"""Status sensors are independent from calendar availability."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory

from .entity import Base


async def async_setup_entry(hass, entry, async_add_entities):
    a = entry.runtime_data
    async_add_entities([Connection(a), *(Status(a, c) for c in a.calendars.values())])


class Connection(Base, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_translation_key = "connection"

    def __init__(self, a):
        super().__init__(a, None, "connection")
        self._attr_options = ["connected", "disconnected", "auth_required", "pending"]
        self._attr_name = f"{self._attr_name} Verbindung"

    @property
    def native_value(self):
        return self.account.connection()


class Status(Base, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_translation_key = "status"

    def __init__(self, a, cal):
        super().__init__(a, cal, "status")
        self._attr_options = ["current", "empty", "degraded", "stale", "unavailable"]
        self._attr_name = f"{self._attr_name} Status"

    @property
    def native_value(self):
        return self.cal.state()

    @property
    def extra_state_attributes(self):
        c = self.cal
        s = c.snapshot
        err = c.error or {}
        return {
            "server_read_at": s.server_read_at if s else None,
            "valid_until": s.valid_until if s else None,
            "covered_until": s.covered_until if s else None,
            "event_count": len(s.events) if s else None,
            "warning_count": s.warnings if s else 0,
            "last_error": err.get("code"),
            "error_at": err.get("time"),
            "error_uid": err.get("uid"),
            "error_date": err.get("date"),
        }
