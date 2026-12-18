"""Bounded read-only DAV transport."""

import asyncio
import hashlib
import ssl
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET

import aiohttp
from yarl import URL

from .const import BASE

ORIGIN = URL(BASE)
D = "{DAV:}"
C = "{urn:ietf:params:xml:ns:caldav}"
NS = 'xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav" xmlns:s="http://calendarserver.org/ns/"'
TOKEN = "<d:sync-token/><s:getctag/>"


class Failure(Exception):
    def __init__(self, code, status=None, delay=None, uid=None, date=None):
        super().__init__(code)
        self.code, self.status, self.delay, self.uid, self.date = (
            code,
            status,
            delay,
            uid,
            date,
        )


def target(base, href):
    try:
        if not href or not str(href).strip():
            raise ValueError
        url = URL(base).join(URL(href))
        if (
            url.origin() != ORIGIN
            or url.raw_user is not None
            or url.raw_password is not None
            or url.fragment
        ):
            raise ValueError
        return url
    except TypeError, ValueError:
        raise Failure("network_error") from None


def failure(status, account, retry=None):
    delay = None
    if retry:
        try:
            delay = (
                int(retry)
                if retry.isdecimal()
                else int(
                    (parsedate_to_datetime(retry) - datetime.now(UTC)).total_seconds()
                )
                + 1
            )
            delay = max(1, delay)
        except ValueError, TypeError, OverflowError:
            pass
    if status == 401 or (account and status == 403):
        return Failure("auth_required", status)
    code = {
        403: "calendar_forbidden",
        404: "calendar_missing",
        429: "rate_limited",
        503: "service_unavailable",
    }.get(status, "server_error" if status >= 500 else "incomplete_response")
    return Failure(code, status, delay)


def status_of(node):
    try:
        return int(node.findtext(D + "status", "").split()[1])
    except ValueError, IndexError:
        raise Failure("incomplete_response") from None


def responses(raw, account):
    try:
        xml = raw.decode("utf-8-sig")
        if "<!DOCTYPE" in xml or "<!ENTITY" in xml or "\x00" in xml:
            raise Failure("incomplete_response")
        root = ET.fromstring(xml)
    except ET.ParseError, UnicodeError:
        raise Failure("incomplete_response") from None
    if (
        root.tag != D + "multistatus"
        or root.find(".//" + D + "error") is not None
        or root.find(D + "next") is not None
    ):
        raise Failure("incomplete_response")
    result = []
    for row in root:
        if row.tag == D + "responsedescription":
            continue
        if row.tag != D + "response" or not (href := row.findtext(D + "href")):
            raise Failure("incomplete_response")
        if row.find(D + "status") is not None and status_of(row) != 200:
            raise failure(status_of(row), account)
        props = ET.Element("properties")
        for group in row.findall(D + "propstat"):
            status = status_of(group)
            if status == 404:
                continue
            if status != 200:
                raise failure(status, account)
            prop = group.find(D + "prop")
            if prop is None:
                raise Failure("incomplete_response")
            props.extend(prop)
        result.append((href, props))
    return result


class Client:
    def __init__(self, session, username, password):
        self.session = session
        self.auth = aiohttp.encode_basic_auth(username, password, encoding="utf-8")
        self.slots = asyncio.Semaphore(2)

    async def request(self, method, href, body="", depth=0, account=False):
        if method not in ("PROPFIND", "REPORT", "GET"):
            raise Failure("network_error")
        url = target(BASE, href)
        headers = {
            "Depth": str(depth),
            "Authorization": self.auth,
            "Content-Type": "application/xml; charset=utf-8",
        }
        try:
            async with self.slots, asyncio.timeout(30):
                for hop in range(4):
                    async with self.session.request(
                        method,
                        url,
                        headers=headers,
                        data=body.encode(),
                        allow_redirects=False,
                        ssl=True,
                    ) as response:
                        if response.status in (301, 302, 307, 308):
                            if hop == 3:
                                raise Failure("network_error")
                            url = target(url, response.headers.get("Location"))
                            continue
                        if response.status not in (200, 207):
                            raise failure(
                                response.status,
                                account,
                                response.headers.get("Retry-After"),
                            )
                        data = bytearray()
                        async for chunk in response.content.iter_chunked(65536):
                            if len(data) + len(chunk) > 16 * 1024**2:
                                raise Failure("limit_exceeded")
                            data.extend(chunk)
                        return url, await asyncio.to_thread(responses, data, account)
        except aiohttp.ClientSSLError, ssl.SSLError:
            raise Failure("tls_error") from None
        except TimeoutError:
            raise Failure("timeout") from None
        except aiohttp.ClientError, OSError, ValueError:
            raise Failure("network_error") from None
        raise Failure("network_error")

    async def props(self, url, fields, depth=0, account=True):
        return await self.request(
            "PROPFIND",
            url,
            f"<d:propfind {NS}><d:prop>{fields}</d:prop></d:propfind>",
            depth,
            account,
        )

    async def discover(self):
        url = ORIGIN
        for tag, name in (
            ("d:current-user-principal", D + "current-user-principal"),
            ("c:calendar-home-set", C + "calendar-home-set"),
        ):
            url, rows = await self.props(url, f"<{tag}/>")
            if len(rows) != 1:
                raise Failure("incomplete_response")
            url = target(url, rows[0][1].findtext(name + "/" + D + "href"))
        url, rows = await self.props(
            url,
            "<d:resourcetype/><d:resource-id/><d:displayname/><c:supported-calendar-component-set/><c:calendar-timezone/>",
            1,
        )
        calendars = {}
        for href, p in rows:
            if p.find(D + "resourcetype/" + C + "calendar") is None:
                continue
            components = p.find(C + "supported-calendar-component-set")
            if components is not None and not any(
                x.get("name") == "VEVENT" for x in components
            ):
                continue
            address = str(target(url, href))
            identity = p.findtext(D + "resource-id/" + D + "href") or address
            key = hashlib.sha256(identity.encode()).hexdigest()
            if key in calendars:
                raise Failure("incomplete_response")
            calendars[key] = {
                "url": address,
                "name": p.findtext(D + "displayname") or key[:8],
                "zone": p.findtext(C + "calendar-timezone") or "",
            }
        return calendars
