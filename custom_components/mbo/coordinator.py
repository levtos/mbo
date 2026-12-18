"""One account, independent calendar refresh tasks and deadlines."""

import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from .dav import Client, Failure
from .errors import LOGGER, Messages, delay_for, repair, retrying
from .fetch import Worker, fetch
from .parsing import calendar_zone
from .store import Cache


def now():
    return datetime.now(UTC)


@contextmanager
def sanitized_errors():
    """Only propagate safe failure codes across the refresh boundary."""
    try:
        yield
    except Failure:
        raise
    except TimeoutError:
        raise Failure("timeout") from None
    except ValueError, OSError, RuntimeError:
        raise Failure("storage_error") from None
    except Exception as error:
        raise Failure("internal_error") from error


class Account:
    def __init__(self, hass, entry, session):
        self.hass, self.entry = hass, entry
        self.options = entry.options
        self.client = Client(session, entry.data["username"], entry.data["password"])
        self.worker = Worker()
        self.calendars = {
            key: Calendar(self, key, settings)
            for key, settings in entry.options["calendars"].items()
        }
        self.listeners = set()
        self.stopped = False
        self.auth = False
        self.clock = now
        self.verbose_until = self.off_timer = self.discovery = None

    def connection(self):
        if self.auth:
            return "auth_required"
        if any(c.reachable for c in self.calendars.values()):
            return "connected"
        if any(c.error for c in self.calendars.values()):
            return "disconnected"
        return "pending"

    def verbose(self):
        return self.verbose_until is not None and self.clock() < self.verbose_until

    def set_verbose(self, enabled):
        if self.off_timer:
            self.off_timer.cancel()
        self.verbose_until = self.clock() + timedelta(hours=1) if enabled else None
        if enabled:
            self.off_timer = asyncio.get_running_loop().call_later(
                3600, self.set_verbose, False
            )
        self.notify()

    async def discover(self):
        if not self.discovery or self.discovery.done():
            self.discovery = self.entry.async_create_background_task(
                self.hass, self.client.discover(), "mbo discovery"
            )
        return await asyncio.shield(self.discovery)

    def reauth(self):
        if not self.auth:
            self.auth = True
            if not self.entry.data.get("auth_blocked"):
                self.hass.config_entries.async_update_entry(
                    self.entry, data={**self.entry.data, "auth_blocked": True}
                )
            for cal in self.calendars.values():
                cal.cancel_timers()
                if cal.task and cal.task is not asyncio.current_task():
                    cal.task.cancel()
            self.entry.async_start_reauth(self.hass)
            self.notify()

    def notify(self):
        for callback in list(self.listeners):
            callback()

    async def restore(self):
        if self.entry.data.get("auth_blocked"):
            self.reauth()
        for cal in self.calendars.values():
            await cal.restore()

    async def close(self):
        self.stopped = True
        tasks = []
        if self.off_timer:
            self.off_timer.cancel()
        if self.discovery:
            self.discovery.cancel()
            tasks.append(self.discovery)
        for cal in self.calendars.values():
            cal.cancel_timers()
            if cal.task and not cal.task.done():
                cal.task.cancel()
                tasks.append(cal.task)
        await asyncio.gather(*tasks, return_exceptions=True)


class Calendar:
    def __init__(self, account, key, settings):
        self.account, self.key, self.settings = account, key, dict(settings)
        self.cache = Cache(account.hass, account.entry.entry_id, key)
        self.task = self.timer = self.expiry = None
        self.messages = Messages(self.settings.get("name", ""))
        self.attempt = 0
        self.next_try = 0.0
        self.reachable = False
        self.snapshot = self.blocked = self.error = None
        self.zone = ZoneInfo(account.hass.config.time_zone)

    async def restore(self):
        try:
            self.zone = await self.account.worker(
                calendar_zone, self.settings.get("zone"), self.zone
            )
            self.snapshot, self.blocked, self.error = await self.cache.load(
                self.settings.get("age", 24), self.zone
            )
        except Failure, TimeoutError:
            self.blocked = "calendar_unreadable"
        if self.settings.get("missing"):
            self.blocked = "calendar_missing"
        self.arm_expiry()

    def state(self):
        if self.account.auth or self.blocked or not self.snapshot:
            return "unavailable"
        if self.account.clock() >= self.snapshot.valid_until:
            return "stale"
        if self.error:
            return "degraded"
        return "current" if self.snapshot.events else "empty"

    def cancel_timers(self):
        for timer in (self.timer, self.expiry):
            if timer:
                timer.cancel()

    def arm_expiry(self):
        if self.expiry:
            self.expiry.cancel()
        if self.snapshot:
            delay = (self.snapshot.valid_until - self.account.clock()).total_seconds()
            if delay > 0:
                self.expiry = asyncio.get_running_loop().call_later(delay, self.expire)

    def expire(self):
        self.arm_expiry()
        self.account.notify()

    def start(self):
        if self.account.stopped or self.account.auth:
            return None
        if asyncio.get_running_loop().time() < self.next_try:
            return None
        if not self.task or self.task.done():
            if self.timer:
                self.timer.cancel()
            self.task = self.account.entry.async_create_background_task(
                self.account.hass, self.refresh(), "mbo refresh"
            )
        return self.task

    async def _read_and_publish(self):
        a = self.account
        if self.blocked == "calendar_unreadable":
            raise Failure(self.blocked)
        try:
            snap = await fetch(
                a.client,
                self.settings,
                None if self.blocked else self.snapshot,
                self.zone,
                a.clock,
                a.worker,
            )
        except Failure as missing:
            if missing.code != "calendar_missing":
                raise
            self.blocked = missing.code
            a.notify()
            found = await a.discover()
            if self.key not in found or found[self.key]["url"] == self.settings["url"]:
                raise
            self.settings.update(found[self.key])
            self.messages.name = self.settings.get("name", "")
            self.zone = await a.worker(
                calendar_zone,
                self.settings.get("zone"),
                ZoneInfo(a.hass.config.time_zone),
            )
            snap = await fetch(
                a.client, self.settings, None, self.zone, a.clock, a.worker
            )
        if a.auth or a.stopped:
            return
        await self.cache.save(snap)
        self.snapshot = snap
        self.blocked = self.error = None
        self.arm_expiry()
        self.attempt = 0
        self.next_try = 0.0
        self.reachable = True
        self.messages.success()
        repair(self)
        if a.verbose():
            for event in snap.events:
                if not a.verbose():
                    break
                LOGGER.debug("MBO %r %r", event.summary, event.location)

    async def refresh(self):
        a = self.account
        delay = self.settings.get("interval", 15) * 60
        try:
            with sanitized_errors():
                await self._read_and_publish()
        except Failure as exc:
            self.reachable = exc.status is not None or exc.code in (
                "event_unreadable",
                "calendar_unreadable",
            )
            self.error = {
                "code": exc.code,
                "time": a.clock().isoformat(),
                "uid": exc.uid,
                "date": exc.date,
            }
            self.messages.failed(a.clock(), exc, retrying(exc, self.attempt))
            if exc.code == "auth_required":
                a.reauth()
            if exc.code in ("calendar_missing", "calendar_forbidden"):
                self.blocked = exc.code
                repair(self, exc.code)
            delay, self.attempt = delay_for(exc, self.attempt, delay)
            self.next_try = (
                asyncio.get_running_loop().time() + delay
                if self.attempt or exc.delay
                else 0.0
            )
            if exc.code != "storage_error":
                try:
                    with sanitized_errors():
                        await self.cache.save(self.snapshot, self.blocked, self.error)
                except Failure as save_error:
                    self.messages.failed(a.clock(), save_error)
        finally:
            if not a.stopped and not a.auth:
                if self.timer:
                    self.timer.cancel()
                self.timer = asyncio.get_running_loop().call_later(delay, self.start)
                a.notify()
