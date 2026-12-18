from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from xml.etree.ElementTree import Element, SubElement
from zoneinfo import ZoneInfo

import pytest

from custom_components.mbo.dav import C, D, Failure
from custom_components.mbo.fetch import Worker, fetch
from custom_components.mbo.models import Snapshot, instant
from custom_components.mbo.parsing import parse

zone = ZoneInfo("Europe/Berlin")
begin = datetime(2025, 12, 1, tzinfo=UTC)
end = datetime(2027, 1, 1, tzinfo=UTC)


def test_all_day(ics):
    events, count = parse([ics, ics, ics.replace("test-1", "test-2")], begin, end, zone)
    assert count == 0 and len(events) == 2
    assert events[0].end == "2026-01-03"
    assert not events[0].overlaps(datetime(2026, 1, 2, 23, tzinfo=UTC), end, zone)
    assert parse([], begin, end, zone) == ((), 0)
    assert parse([ics.replace("SUMMARY:", "summary :")], begin, end, zone)[1] == 1


@pytest.mark.parametrize(
    "a,b,h",
    [
        ("20260329", "20260330", 23),
        ("20261025", "20261026", 25),
        ("20251231", "20260101", 24),
    ],
)
def test_days(ics, a, b, h):
    event = parse(
        [ics.replace("20260101", a).replace("20260103", b)], begin, end, zone
    )[0][0]
    start, stop = event.times()
    assert instant(stop, zone) - instant(start, zone) == timedelta(hours=h)


def test_recurrence(ics):
    raw = ics.replace(
        "SUMMARY:",
        "RRULE:FREQ=DAILY;COUNT=4\nEXDATE;VALUE=DATE:20260102\nRDATE;VALUE=DATE:20260107\nSUMMARY:",
    ).replace(
        "END:VCALENDAR",
        "BEGIN:VEVENT\nUID:test-1\nRECURRENCE-ID;VALUE=DATE:20260103\nDTSTART;VALUE=DATE:20260105\nDTEND;VALUE=DATE:20260106\nSUMMARY:Moved\nEND:VEVENT\nEND:VCALENDAR",
    )
    assert [e.start for e in parse([raw], begin, end, zone)[0]] == [
        "2026-01-01",
        "2026-01-04",
        "2026-01-05",
        "2026-01-07",
    ]


def test_broken(ics):
    with pytest.raises(Failure, match="event_unreadable"):
        parse([ics, ics.replace("20260101", "bad")], begin, end, zone)
    with pytest.raises(Failure, match="calendar_unreadable"):
        parse(["broken"], begin, end, zone)


async def test_token(clock, ics):
    c = AsyncMock()
    p = Element("p")
    SubElement(p, D + "sync-token").text = "v1"
    c.props.return_value = ("", [("/", p)])
    data = Element("p")
    SubElement(data, C + "calendar-data").text = ics
    c.request.return_value = ("", [("/", data)])

    async def read(old, **options):
        return await fetch(
            c, {"url": "/", **options}, old, zone, lambda: clock[0], Worker()
        )

    first = await read(None)
    clock[0] += timedelta(minutes=1)
    second = await read(first)
    assert second.server_read_at == clock[0] and c.request.await_count == 1
    third = await read(second, future=26)
    clock[0] += timedelta(days=1)
    await read(third, future=26)
    assert c.request.await_count == 3
    assert Snapshot.restore(first.dump(), 24, zone) == first
    with pytest.raises(Failure, match="stale"):
        Snapshot.restore(first.dump(), 24, zone).read(clock[0], begin, end, zone)
