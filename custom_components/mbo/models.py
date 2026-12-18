"""Immutable published calendar data."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from dateutil.relativedelta import relativedelta

from .dav import Failure


def window(now, zone, settings):
    today = now.astimezone(zone).date()
    return tuple(
        datetime.combine(today + relativedelta(months=n), time(), zone).astimezone(UTC)
        for n in (-settings.get("past", 1), settings.get("future", 25))
    )


def instant(v, zone):
    if isinstance(v, datetime):
        if v.tzinfo is None:
            raise ValueError
        return v.astimezone(UTC)
    return datetime.combine(v, time(), zone).astimezone(UTC)


@dataclass(frozen=True)
class Event:
    uid: str
    recurrence_id: str
    summary: str
    start: str
    end: str
    location: str | None

    def times(self):
        parse = date.fromisoformat if len(self.start) == 10 else datetime.fromisoformat
        if (len(self.start) == 10) != (len(self.end) == 10):
            raise ValueError
        return parse(self.start), parse(self.end)

    def overlaps(self, start, end, zone):
        a, b = self.times()
        return instant(a, zone) < end and instant(b, zone) > start


@dataclass(frozen=True)
class Snapshot:
    covered_from: datetime
    covered_until: datetime
    server_read_at: datetime
    valid_until: datetime
    token: str | None
    events: tuple[Event, ...]
    zone: str
    warnings: int = 0

    def covers(self, start, end):
        return self.covered_from <= start < end <= self.covered_until

    def read(self, now, start, end, zone):
        if now >= self.valid_until:
            raise Failure("stale")
        if not self.covers(start, end):
            raise Failure("out_of_range")
        return [e for e in self.events if e.overlaps(start, end, zone)]

    def dump(self):
        from dataclasses import asdict

        data = asdict(self)
        for k in ("covered_from", "covered_until", "server_read_at", "valid_until"):
            data[k] = data[k].isoformat()
        data["events"] = list(data["events"])
        return data

    @classmethod
    def restore(cls, data, age, zone):
        fields = dict(data)
        for k in ("covered_from", "covered_until", "server_read_at", "valid_until"):
            fields[k] = datetime.fromisoformat(fields[k])
            if fields[k].tzinfo is None:
                raise ValueError
        fields["events"] = tuple(Event(**e) for e in fields["events"])
        fields["valid_until"] = min(
            fields["valid_until"], fields["server_read_at"] + timedelta(hours=age)
        )
        result = cls(**fields)
        if (
            result.zone != str(zone)
            or result.covered_from >= result.covered_until
            or result.server_read_at >= result.valid_until
        ):
            raise ValueError
        for e in result.events:
            a, b = e.times()
            if (
                instant(a, zone) >= instant(b, zone)
                or not e.uid
                or not isinstance(e.summary, str)
            ):
                raise ValueError
        return result
