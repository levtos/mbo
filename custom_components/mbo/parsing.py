"""Parse a whole DAV result before publishing any part of it."""

import re
from datetime import datetime
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events

from .dav import Failure
from .models import Event, instant


def calendar_zone(value, fallback):
    if not value:
        return fallback
    try:
        if "BEGIN:" not in value:
            return ZoneInfo(value.strip())
        tz = icalendar.Calendar.from_ical(value).walk("VTIMEZONE")[0]
        return tz.to_tz()
    except ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError:
        raise Failure("calendar_unreadable") from None


def normalize(text):
    lines = []
    count = int("\r" in text.replace("\r\n", ""))
    for line in re.sub(
        r"\n[ \t]", "", text.replace("\r\n", "\n").replace("\r", "\n")
    ).splitlines():
        if not line:
            continue
        match = re.fullmatch(r"([^;:]*)([;:]?)(.*)", line)
        if not match:
            raise Failure("calendar_unreadable")
        name, sep, rest = match.groups()
        if not sep or not name.strip():
            raise Failure("calendar_unreadable")
        key = name.strip().upper()
        if key in {"BEGIN", "END", "RRULE", "EXRULE"}:
            rest = rest.strip().upper()
        elif key in {"DTSTART", "DTEND", "EXDATE", "RDATE", "RECURRENCE-ID", "DTSTAMP"}:
            rest = rest.strip()
        fixed = key + sep + rest
        count += int(fixed != line)
        lines.append(fixed)
    return "\r\n".join(lines) + "\r\n", count


def limited(component, start, end, zone):
    # Bound expansion even for recurrences starting far outside the window.
    rules = component.get("RRULE", [])
    total = 0
    for rule in rules if isinstance(rules, list) else [rules]:
        freq = str(rule["FREQ"][0])
        step = {
            "SECONDLY": 1,
            "MINUTELY": 60,
            "HOURLY": 3600,
            "DAILY": 86400,
            "WEEKLY": 604800,
            "MONTHLY": 2419200,
            "YEARLY": 31536000,
        }[freq]
        first = component.decoded("DTSTART")
        if isinstance(first, datetime) and first.tzinfo is None:
            first = first.replace(tzinfo=zone)
        periods = max(
            1,
            (end - instant(first, zone)).total_seconds()
            / step
            / max(1, int(rule.get("INTERVAL", [1])[0]))
            + 1,
        )
        if int(rule.get("INTERVAL", [1])[0]) < 1:
            raise ValueError
        for key in rule:
            if key.startswith("BY"):
                periods *= len(rule[key])
        total += periods
    if total > 250000:
        raise Failure("limit_exceeded")
    return total


def parse(payloads, start, end, zone):
    output: dict[tuple[str, str], Event] = {}
    warnings = 0
    budget = 0
    seen: dict[tuple[str, str], bytes] = {}
    for raw in payloads:
        uid = day = None
        try:
            text, n = normalize(raw)
            warnings += n
            cal = icalendar.Calendar.from_ical(text)
            items = cal.walk("VEVENT")
            if (
                cal.name != "VCALENDAR"
                or not items
                or text.count("\r\nBEGIN:VEVENT\r\n") != len(items)
                or text.count("\r\nEND:VEVENT\r\n") != len(items)
            ):
                raise Failure("calendar_unreadable")
            for item in items:
                uid = str(item.get("UID", ""))
                day = None
                if not uid or item.errors or isinstance(item["UID"], list):
                    raise ValueError
                first = item.decoded("DTSTART")
                day = first.isoformat()[:10]
                if "DTEND" in item and (
                    "DURATION" in item
                    or isinstance(first, datetime)
                    != isinstance(item.decoded("DTEND"), datetime)
                ):
                    raise ValueError
                for field in ("DTSTART", "DTEND", "RECURRENCE-ID"):
                    if (
                        field in item
                        and isinstance(item[field].dt, datetime)
                        and item[field].dt.tzinfo is None
                    ):
                        if item[field].params.get("TZID"):
                            raise ValueError
                        item[field].dt = item[field].dt.replace(tzinfo=zone)
                if instant(item.end, zone) <= instant(item.start, zone):
                    raise ValueError
                ident = (uid, str(item.get("RECURRENCE-ID", "")))
                signature = item.to_ical()
                if seen.setdefault(ident, signature) != signature:
                    raise ValueError
                budget += limited(item, start, end, zone)
                if budget > 250000:
                    raise Failure("limit_exceeded")
            for instance in recurring_ical_events.of(
                cal, skip_bad_series=False
            ).between(start.astimezone(zone), end.astimezone(zone)):
                uid = str(instance["UID"])
                a, b = instance.start, instance.end
                day = a.isoformat()[:10]
                if isinstance(a, datetime) != isinstance(b, datetime) or instant(
                    a, zone
                ) >= instant(b, zone):
                    raise ValueError
                rid = instance.decoded("RECURRENCE-ID", a).isoformat()
                e = Event(
                    uid,
                    rid,
                    str(instance.get("SUMMARY", "")),
                    a.isoformat(),
                    b.isoformat(),
                    str(instance["LOCATION"]) if "LOCATION" in instance else None,
                )
                if not e.overlaps(start, end, zone):
                    continue
                if output.setdefault((uid, rid), e) != e:
                    raise ValueError
                if len(output) > 50000:
                    raise Failure("limit_exceeded")
        except Failure:
            raise
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            IndexError,
            OverflowError,
            RuntimeError,
            AssertionError,
        ):
            raise Failure(
                "event_unreadable"
                if uid or "BEGIN:VEVENT" in raw.upper()
                else "calendar_unreadable",
                uid=uid,
                date=day,
            ) from None
    return tuple(
        sorted(output.values(), key=lambda e: instant(e.times()[0], zone))
    ), warnings
