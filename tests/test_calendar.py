import json
from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.mbo.calendar import MboCalendar
from custom_components.mbo.coordinator import Calendar
from custom_components.mbo.fetch import Worker
from custom_components.mbo.models import Event, Snapshot


def normalize_events(response, key, start, end, zone):
    # Local copy of the input rules, deliberately independent of Prisma.
    assert key in response and isinstance(response[key]["events"], list)
    assert (
        len(response[key]["events"]) <= 1000
        and len(json.dumps(response).encode()) <= 1048576
    )
    result = []
    for e in response[key]["events"]:

        def stamp(value):
            if len(value) == 10:
                return datetime.combine(date.fromisoformat(value), time(), zone), True
            dt = datetime.fromisoformat(value)
            assert dt.tzinfo
            return dt.astimezone(UTC), False

        a, day = stamp(e["start"])
        b, other = stamp(e["end"])
        assert day == other and b > a
        if a < end and b > start:
            result.append(e["summary"])
    return result


@pytest.mark.parametrize(("age", "elapsed"), [(24, 25), (2, 3)])
async def test_expired_after_restart(hass, clock, age, elapsed):
    account = SimpleNamespace(
        clock=lambda: clock[0],
        entry=SimpleNamespace(entry_id="restart"),
        worker=Worker(),
        auth=False,
        hass=hass,
    )
    s = clock[0]
    original = Calendar(account, "key", {"name": "Example"})
    saved = Snapshot(
        s,
        s + timedelta(days=3),
        s,
        s + timedelta(hours=24),
        None,
        (),
        str(original.zone),
    )
    await original.cache.save(saved)
    clock[0] += timedelta(hours=elapsed)
    restored = Calendar(account, "key", {"name": "Example", "age": age})
    await restored.restore()
    assert restored.snapshot.server_read_at == s
    assert restored.snapshot.valid_until == s + timedelta(hours=age)
    assert restored.state() == "stale"
    entity = MboCalendar(account, restored)
    assert not entity.available
    with pytest.raises(HomeAssistantError, match="stale"):
        await entity.async_get_events(hass, s, s + timedelta(hours=1))


async def test_boundary(clock):
    hass = MagicMock()
    hass.config.time_zone = "UTC"
    a = SimpleNamespace(
        clock=lambda: clock[0],
        entry=SimpleNamespace(entry_id="entry"),
        auth=False,
        hass=hass,
    )
    c = Calendar(a, "key", {"name": "Example"})
    s = clock[0]
    end = s + timedelta(days=2)
    due = s + timedelta(hours=2)
    c.snapshot = Snapshot(
        s,
        end,
        s,
        due,
        None,
        (Event("1", "1", "Example", "2026-01-01", "2026-01-03", None),),
        "UTC",
    )
    entity = MboCalendar(a, c)
    clock[0] = due - timedelta(microseconds=1)
    assert entity.available and entity.event
    c.error = {"code": "timeout"}
    assert c.state() == "degraded"
    assert len(await entity.async_get_events(hass, s, end)) == 1
    with pytest.raises(HomeAssistantError, match="out_of_range"):
        await entity.async_get_events(hass, s, end + timedelta(days=1))
    for clock[0] in (due, due + timedelta(seconds=1)):
        assert not entity.available and entity.event is None and c.state() == "stale"
        with pytest.raises(HomeAssistantError, match="stale"):
            await entity.async_get_events(hass, s, end)
