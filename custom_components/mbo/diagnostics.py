"""No account identifiers, event data, DAV addresses or raw errors."""


async def async_get_config_entry_diagnostics(hass, entry):
    a = entry.runtime_data
    return {
        "connection": a.connection(),
        "calendars": [
            {
                "status": c.state(),
                "error": (c.error or {}).get("code"),
                "count": len(c.snapshot.events) if c.snapshot else None,
                "warnings": c.snapshot.warnings if c.snapshot else 0,
            }
            for c in a.calendars.values()
        ],
    }
