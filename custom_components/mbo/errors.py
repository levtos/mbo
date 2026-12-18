"""Safe, rate-limited diagnostics for an account."""

import logging
from datetime import timedelta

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


def delay_for(exc, attempt, normal):
    if exc.code not in RETRY:
        return normal, attempt
    if attempt >= 3:
        return max(normal, exc.delay or 0), 3
    return exc.delay or (5, 30, 120)[attempt], attempt + 1


def repair(cal, code=None):
    from homeassistant.helpers import issue_registry as ir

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
    def __init__(self):
        self.notices = {}

    def failed(self, now, exc):
        key = (exc.code, exc.status)
        last, count = self.notices.get(key, (None, 0))
        count += 1
        if last is None or now - last >= timedelta(hours=1):
            LOGGER.warning("MBO %s HTTP=%s count=%d", exc.code, exc.status, count)
            last, count = now, 0
        self.notices[key] = last, count

    def success(self):
        if self.notices:
            LOGGER.info("MBO recovered")
            self.notices.clear()
