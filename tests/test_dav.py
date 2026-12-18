import ssl
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from custom_components.mbo.dav import Client, Failure


def reply(status=207, location="/next", xml="", retry="10"):
    async def chunks(size):
        yield (
            f'<multistatus xmlns="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">{xml}</multistatus>'
        ).encode()

    obj = MagicMock()
    obj.__aenter__.return_value = obj
    obj.status = status
    obj.headers = {"Location": location, "Retry-After": retry}
    obj.content.iter_chunked = chunks
    return obj


def server(*replies):
    session = MagicMock()
    session.request.side_effect = replies
    return Client(session, "test", "secret")


@pytest.mark.parametrize("method", ["PROPFIND", "REPORT"])
@pytest.mark.parametrize("status", [301, 302, 307, 308])
async def test_redirect(method, status):
    c = server(reply(status), reply(status), reply(status), reply())
    await c.request(method, "/", "body")
    calls = c.session.request.call_args_list
    assert len(calls) == 4
    for call in calls:
        assert call.args[0] == method and call.kwargs["data"] == b"body"
        assert call.kwargs["ssl"] and not call.kwargs["allow_redirects"]


@pytest.mark.parametrize(
    "url",
    [
        "//example.invalid",
        "http://dav.mailbox.org",
        "https://u:p@dav.mailbox.org",
        "https://dav.mailbox.org:99",
        "/next",
    ],
)
async def test_redirect_rejected(url):
    c = server(*[reply(307, url) for _ in range(4)])
    with pytest.raises(Failure, match="network_error"):
        await c.request("REPORT", "/")
    assert c.session.request.call_count == (4 if url == "/next" else 1)


async def test_read_only():
    c = server()
    for method in ["PUT", "POST", "DELETE", "MOVE", "PROPPATCH", "MKCALENDAR"]:
        with pytest.raises(Failure):
            await c.request(method, "/")
    c.session.request.assert_not_called()


def test_read_only_source():
    import ast

    for path in Path("custom_components/mbo").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert node.value.upper() not in {
                    "PUT",
                    "POST",
                    "DELETE",
                    "MOVE",
                    "PROPPATCH",
                    "MKCALENDAR",
                }


def row(value):
    return f"<response><href>/x</href><propstat><prop>{value}</prop><status>HTTP/1.1 200 OK</status></propstat></response>"


async def test_discovery():
    c = server(
        reply(
            xml=row("<current-user-principal><href>/p</href></current-user-principal>")
        ),
        reply(xml=row("<c:calendar-home-set><href>/home</href></c:calendar-home-set>")),
        reply(
            xml=row(
                "<resourcetype><c:calendar/></resourcetype><displayname>Example</displayname>"
            )
        ),
    )
    assert next(iter((await c.discover()).values()))["name"] == "Example"


@pytest.mark.parametrize(
    "error,code",
    [
        (401, "auth_required"),
        (403, "auth_required"),
        (ssl.SSLError(), "tls_error"),
        (TimeoutError(), "timeout"),
    ],
)
async def test_account(error, code):
    c = server(reply(error) if isinstance(error, int) else error)
    with pytest.raises(Failure, match=code):
        await c.discover()
    assert c.session.request.call_count == 1
