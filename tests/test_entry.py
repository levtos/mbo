from datetime import timedelta
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mbo.models import Event, Snapshot

from .test_calendar import normalize_events


async def test_service_and_removal(hass, enable_custom_integrations):
    now = dt_util.utcnow().replace(microsecond=0)
    end = now + timedelta(hours=1)
    event = Event("one", "rid", "Sample", now.isoformat(), end.isoformat(), None)
    snap = Snapshot(
        now - timedelta(days=1),
        end + timedelta(days=1),
        now,
        end,
        None,
        (event,),
        "UTC",
    )
    entry = MockConfigEntry(
        domain="mbo",
        data={"username": "synthetic", "password": "secret"},
        options={"calendars": {"a": {"url": "/a", "name": "Example"}}},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.mbo.coordinator.fetch", return_value=snap):
        assert await hass.config_entries.async_setup(entry.entry_id)
        c = entry.runtime_data.calendars["a"]
        await c.task
        assert c.snapshot == snap and c.state() == "current"
        key = hass.states.async_entity_ids("calendar")[0]
        response = await hass.services.async_call(
            "calendar",
            "get_events",
            {"entity_id": key, "start_date_time": now, "end_date_time": end},
            blocking=True,
            return_response=True,
        )
        assert normalize_events(response, key, now, end, now.tzinfo) == ["Sample"]
        hass.config_entries.async_update_entry(entry, options={"calendars": {}})
        await hass.async_block_till_done()
        assert not hass.states.get(key) and entry.data["password"] == "secret"
        assert not await c.cache.store().async_load()
        await hass.config_entries.async_remove(entry.entry_id)


async def test_selection(hass, enable_custom_integrations):
    found = {
        "key": {"name": "Example", "url": "/a"},
        "new": {"name": "Another", "url": "/b"},
    }
    with (
        patch("custom_components.mbo.dav.Client.discover", return_value=found),
        patch("custom_components.mbo.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_init(
            "mbo",
            context={"source": config_entries.SOURCE_USER},
            data={"username": "demo@example.invalid", "password": "secret"},
        )
        assert result["step_id"] == "select"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"calendars": ["key"]}
        )
        entry = result["result"]
        assert list(entry.options["calendars"]) == ["key"]
        await hass.async_block_till_done()
        found.pop("key")
        options = await hass.config_entries.options.async_init(entry.entry_id)
        choices = next(iter(options["data_schema"].schema.values())).config["options"]
        assert {o["label"] for o in choices} == {"Example (−)", "Another (+)"}
        settings = await hass.config_entries.options.async_configure(
            options["flow_id"], {"calendars": ["new"]}
        )
        assert settings["step_id"] == "settings"
        await hass.config_entries.options.async_configure(
            settings["flow_id"], {"past": 1, "future": 25, "interval": 30, "age": 2}
        )
        assert list(entry.options["calendars"]) == ["new"]
        assert entry.options["calendars"]["new"]["age"] == 2
        await hass.async_block_till_done()
