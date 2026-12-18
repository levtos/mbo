"""Confirm a covered window or perform a complete REPORT."""

import asyncio
from dataclasses import replace
from datetime import timedelta

from .dav import NS, TOKEN, C, D, Failure
from .models import Snapshot, window
from .parsing import parse


async def token(client, url):
    _, rows = await client.props(url, TOKEN, account=False)
    if len(rows) != 1:
        return None
    props = rows[0][1]
    for field in (D + "sync-token", "{http://calendarserver.org/ns/}getctag"):
        if value := props.findtext(field):
            return field + value
    return None


async def fetch(client, settings, old, zone, clock, worker):
    start, end = window(clock(), zone, settings)
    age = timedelta(hours=settings.get("age", 24))
    url = settings["url"]
    before = await token(client, url)
    if (
        before
        and old
        and before == old.token
        and old.covers(start, end)
        and str(zone) == old.zone
    ):
        now = clock()
        return replace(old, server_read_at=now, valid_until=now + age)
    fmt = "%Y%m%dT%H%M%SZ"
    query = f'<c:calendar-query {NS}><d:prop><c:calendar-data/></d:prop><c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT"><c:time-range start="{start:{fmt}}" end="{end:{fmt}}"/></c:comp-filter></c:comp-filter></c:filter></c:calendar-query>'
    _, rows = await client.request("REPORT", url, query, 1)
    now = clock()
    payloads = []
    for _, props in rows:
        parts = props.findall(C + "calendar-data")
        if len(parts) != 1 or not parts[0].text:
            raise Failure("incomplete_response")
        payloads.append(parts[0].text)
    if before and before != await token(client, url):
        raise Failure("source_changed")
    events, warnings = await worker(parse, payloads, start, end, zone)
    return Snapshot(
        start,
        end,
        now,
        now + age,
        before,
        events,
        str(zone),
        warnings + (old.warnings if old else 0),
    )


class Worker:
    def __init__(self):
        self.slots = asyncio.Semaphore(2)

    async def __call__(self, func, *args):
        async with asyncio.timeout(30):
            await self.slots.acquire()
            job = asyncio.get_running_loop().run_in_executor(None, func, *args)

            def finished(future):
                self.slots.release()
                if not future.cancelled():
                    future.exception()

            job.add_done_callback(finished)
            return await asyncio.shield(job)
