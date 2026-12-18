import logging
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.mbo.coordinator import Account
from custom_components.mbo.dav import Failure, failure
from custom_components.mbo.diagnostics import async_get_config_entry_diagnostics
from custom_components.mbo.errors import Messages, delay_for
from custom_components.mbo.models import Event, Snapshot


def test_backoff():
    assert delay_for(failure(429, False, "65"), 0, 900) == (65, 1)
    for code in (
        "service_unavailable",
        "server_error",
        "network_error",
        "timeout",
        "tls_error",
    ):
        assert [delay_for(Failure(code), i, 900)[0] for i in range(4)] == [
            5,
            30,
            120,
            900,
        ]


def test_extended_outage():
    attempt = 0
    delays = []
    for _ in range(5):
        delay, attempt = delay_for(failure(503, False), attempt, 900)
        delays.append(delay)
    assert delays == [5, 30, 120, 900, 900]
    assert delay_for(Failure("internal_error"), attempt, 900) == (900, 3)
    assert delay_for(failure(503, False, "1200"), attempt, 900) == (1200, 3)


async def test_unexpected_error(account, caplog):
    caplog.set_level(logging.DEBUG, logger="custom_components.mbo")
    c = account.calendars["one"]
    old = c.snapshot
    with patch(
        "custom_components.mbo.coordinator.fetch",
        side_effect=KeyError("private payload"),
    ):
        await c.refresh()
    assert c.error["code"] == "internal_error"
    assert c.snapshot is old and c.state() == "degraded"
    assert "private payload" not in caplog.text and "internal_error" in caplog.text
    assert all(record.exc_info is None for record in caplog.records)
    with patch("custom_components.mbo.coordinator.fetch", return_value=old):
        c.attempt = 3
        await c.refresh()
    assert c.attempt == 0 and c.error is None


def test_messages(caplog, clock):
    caplog.set_level(logging.DEBUG, logger="custom_components.mbo")
    m = Messages()
    for _ in range(64):
        m.failed(clock[0], Failure("event_unreadable", uid="Private"))
    assert len(caplog.records) == 1
    m.failed(clock[0] + timedelta(hours=1), Failure("event_unreadable"))
    m.success()
    m.success()
    assert len(caplog.records) == 3 and "Private" not in caplog.text


@pytest.fixture
def account(clock):
    hass = MagicMock()
    hass.config.time_zone = "UTC"
    entry = MagicMock(
        entry_id="entry",
        data={"username": "user", "password": "Secret"},
        options={
            "calendars": {
                "one": {"name": "A", "url": "/old"},
                "two": {"name": "B", "url": "/other"},
            }
        },
    )
    a = Account(hass, entry, None)
    entry.runtime_data = a
    a.clock = lambda: clock[0]
    for c in a.calendars.values():
        c.cache = AsyncMock()
        c.snapshot = Snapshot(
            clock[0],
            clock[0] + timedelta(days=2),
            clock[0],
            clock[0] + timedelta(days=1),
            None,
            (Event("id", "rid", "Private", "2026-01-01", "2026-01-02", "Place"),),
            "UTC",
        )
    with patch("custom_components.mbo.coordinator.repair"):
        yield a
    for c in a.calendars.values():
        c.cancel_timers()
    if a.off_timer:
        a.off_timer.cancel()


@pytest.mark.parametrize(
    "code",
    [
        "calendar_forbidden",
        "calendar_missing",
        "auth_required",
        "event_unreadable",
        "timeout",
        "service_unavailable",
    ],
)
async def test_isolation(account, code):
    c, other = account.calendars.values()
    old = c.snapshot
    account.discover = AsyncMock(return_value={})
    with patch("custom_components.mbo.coordinator.fetch", side_effect=Failure(code)):
        await c.refresh()
    assert c.snapshot is old
    if code == "auth_required":
        account.reauth()
        account.entry.async_start_reauth.assert_called_once()
        assert other.state() == "unavailable" and not c.start()
    else:
        assert other.state() == "current"
        assert c.state() == (
            "unavailable" if code.startswith("calendar") else "degraded"
        )
    assert c.error["code"] == code


async def test_moved(account):
    c = account.calendars["one"]
    account.discover = AsyncMock(return_value={"one": {"url": "/new"}})
    with patch(
        "custom_components.mbo.coordinator.fetch",
        side_effect=[Failure("calendar_missing"), c.snapshot],
    ):
        await c.refresh()
    assert c.settings["url"] == "/new" and c.state() == "current"


async def test_private(account, caplog, clock):
    caplog.set_level(logging.DEBUG, logger="custom_components.mbo")
    c = account.calendars["one"]
    with patch("custom_components.mbo.coordinator.fetch", return_value=c.snapshot):
        await c.refresh()
        report = str(await async_get_config_entry_diagnostics(None, account.entry))
        for value in ("Private", "Place", "Secret", "/old"):
            assert value not in report + caplog.text
        account.set_verbose(True)
        previous = c.timer
        await c.refresh()
        assert previous.cancelled()
        assert (
            "Private" in caplog.text
            and "Place" in caplog.text
            and "Secret" not in caplog.text
        )
        caplog.clear()
        account.set_verbose(False)
        await c.refresh()
        account.set_verbose(True)
        clock[0] += timedelta(hours=1)
        await c.refresh()
        assert not account.verbose() and "Private" not in caplog.text


def warnings(caplog):
    return [r for r in caplog.records if r.levelno >= logging.WARNING]


def infos(caplog):
    return [r for r in caplog.records if r.levelno == logging.INFO]


async def test_single_retryable_failure_is_quiet(account, caplog):
    caplog.set_level(logging.DEBUG, logger="custom_components.mbo")
    c = account.calendars["one"]
    with patch(
        "custom_components.mbo.coordinator.fetch",
        side_effect=[Failure("server_error", 500), c.snapshot],
    ):
        await c.refresh()
        await c.refresh()
    assert not warnings(caplog) and not infos(caplog)
    assert "MBO A: server_error HTTP=500 count=1" in caplog.text
    assert c.attempt == 0 and c.error is None


async def test_persistent_failure_warns_once_with_name(account, caplog, clock):
    caplog.set_level(logging.DEBUG, logger="custom_components.mbo")
    c = account.calendars["one"]
    failing = Failure("server_error", 500)
    with patch(
        "custom_components.mbo.coordinator.fetch",
        side_effect=[failing] * 7 + [c.snapshot],
    ):
        for _ in range(3):
            await c.refresh()
        assert not warnings(caplog)
        await c.refresh()
        assert [r.getMessage() for r in warnings(caplog)] == [
            "MBO A: server_error HTTP=500 count=4"
        ]
        for _ in range(2):
            await c.refresh()
        assert len(warnings(caplog)) == 1
        clock[0] += timedelta(hours=1)
        await c.refresh()
        assert [r.getMessage() for r in warnings(caplog)][1:] == [
            "MBO A: server_error HTTP=500 count=3"
        ]
        await c.refresh()
    assert [r.getMessage() for r in infos(caplog)] == ["MBO A: recovered"]
    for private in ("Private", "Place", "/old"):
        assert private not in caplog.text
    assert "MBO B" not in caplog.text


async def test_no_retry_failure_warns_immediately(account, caplog):
    caplog.set_level(logging.DEBUG, logger="custom_components.mbo")
    c = account.calendars["two"]
    with patch(
        "custom_components.mbo.coordinator.fetch",
        side_effect=Failure("auth_required", 401),
    ):
        await c.refresh()
    assert [r.getMessage() for r in warnings(caplog)] == [
        "MBO B: auth_required HTTP=401 count=1"
    ]
