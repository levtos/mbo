"""Safe, rate-limited diagnostics for an account."""

import logging
from datetime import timedelta

from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN

LOGGER = logging.getLogger(__package__)
RETRY = {
    "rate_limited",
    "service_unavailable",
    "server_error",
    "network_error",
    "tls_error",
    "timeout",
}
BACKOFF = (5, 30, 120)


def delay_for(exc, attempt, normal):
    if exc.code not in RETRY:
        return normal, attempt
    if attempt >= len(BACKOFF):
        return max(normal, exc.delay or 0), len(BACKOFF)
    return exc.delay or BACKOFF[attempt], attempt + 1


def retrying(exc, attempt):
    """True while a retry is still scheduled for this failure."""
    return exc.code in RETRY and attempt < len(BACKOFF)


def repair(cal, code=None):
    account = cal.account
    key = account.entry.entry_id + "_" + cal.key
    if code:
        ir.async_create_issue(
            account.hass,
            DOMAIN,
            key,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=code,
        )
    else:
        ir.async_delete_issue(account.hass, DOMAIN, key)


class Messages:
    """Log failures of one calendar without flooding the log.

    A failure that still has a retry scheduled is only counted and logged at
    DEBUG. Everything else is a WARNING, summarised at most once an hour.
    """

    def __init__(self, name=""):
        self.name = name
        self.notices = {}
        self.warned = False

    def failed(self, now, exc, retry=False):
        key = (exc.code, exc.status)
        last, count = self.notices.get(key, (None, 0))
        count += 1
        if retry:
            LOGGER.debug(
                "%s %s HTTP=%s count=%d", self.who, exc.code, exc.status, count
            )
        elif last is None or now - last >= timedelta(hours=1):
            LOGGER.warning(
                "%s %s HTTP=%s count=%d", self.who, exc.code, exc.status, count
            )
            last, count = now, 0
            self.warned = True
        self.notices[key] = last, count

    @property
    def who(self):
        return f"MBO {self.name}:" if self.name else "MBO"

    def success(self):
        if self.warned:
            LOGGER.info("%s recovered", self.who)
        self.notices.clear()
        self.warned = False
