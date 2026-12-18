"""Read-only Mailbox.org calendars."""

PLATFORMS = ["calendar", "button", "sensor", "switch"]


async def async_setup_entry(hass, entry):
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    from .coordinator import Account

    account = Account(hass, entry, async_get_clientsession(hass))
    entry.runtime_data = account
    await account.restore()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(options_changed))
    for cal in account.calendars.values():
        cal.start()
    return True


async def options_changed(hass, entry):
    from homeassistant.helpers import entity_registry as er

    from .errors import repair

    account = entry.runtime_data
    if account.options == entry.options:
        return
    removed = account.calendars.keys() - entry.options["calendars"].keys()
    await account.close()
    registry = er.async_get(hass)
    for key in removed:
        cal = account.calendars[key]
        await cal.cache.remove()
        repair(cal)
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            if entity.unique_id.startswith(f"{entry.entry_id}_{key}_"):
                registry.async_remove(entity.entity_id)
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass, entry):
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.close()
    return True


async def async_remove_entry(hass, entry):
    from homeassistant.helpers import issue_registry as ir

    from .store import Cache

    for key in entry.options["calendars"]:
        await Cache(hass, entry.entry_id, key).remove()
        ir.async_delete_issue(hass, "mbo", entry.entry_id + "_" + key)
