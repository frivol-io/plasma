"""The MCP server over Streamable HTTP: the same tools and read-only rules as stdio, served at `/mcp`.

Run it with ``plasma mcp --http [ADDR]`` (default ``127.0.0.1:8000``). It speaks the MCP
[Streamable HTTP transport](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports#streamable-http):
the client POSTs JSON-RPC messages to ``/mcp`` and gets plain JSON-RPC responses
(``application/json``) — every request gets exactly one response, so the specification needs no SSE
stream here — and notifications are answered with ``202 Accepted``. The transport is stateless: each
POST is independent, there is no session id, and GET/DELETE are not served. With ``--token TOKEN``
every request must carry ``Authorization: Bearer TOKEN`` or it gets ``401``.

>>> parse_addr("8000")
('127.0.0.1', 8000)
"""

import hmac
import ipaddress
from collections.abc import Mapping

import uvicorn
from starlette.responses import JSONResponse

from plasma.mcp.session import Session

DEFAULT_HTTP_HOST = "127.0.0.1"
DEFAULT_HTTP_PORT = 8000
DEFAULT_HTTP_ADDR = f"{DEFAULT_HTTP_HOST}:{DEFAULT_HTTP_PORT}"
MCP_PATH = "/mcp"


def parse_addr(addr: str) -> tuple[str, int]:
    """Parse a ``--http`` address ``[host]:port`` into a ``(host, port)`` pair; a bare port binds loopback.

    >>> parse_addr(":9000")
    ('127.0.0.1', 9000)
    >>> parse_addr("0.0.0.0:8000")
    ('0.0.0.0', 8000)
    >>> parse_addr("localhost:8080")
    ('localhost', 8080)
    >>> parse_addr("[::1]:8000")
    ('::1', 8000)
    >>> parse_addr("orders=data/orders.parquet")
    Traceback (most recent call last):
    ...
    ValueError: `orders=data/orders.parquet` is not an address to listen on; use `[host]:port` like `127.0.0.1:8000` (a SOURCE belongs before `--http`, or write `--http=ADDR`)
    >>> parse_addr("127.0.0.1:0")
    Traceback (most recent call last):
    ...
    ValueError: `127.0.0.1:0` is not an address to listen on; use `[host]:port` like `127.0.0.1:8000` (a SOURCE belongs before `--http`, or write `--http=ADDR`)
    """
    text = str(addr).strip()
    host, sep, port = text.rpartition(":")
    if not sep:
        host, port = "", text
    bracketed = host.startswith("[") and host.endswith("]")
    if bracketed:
        host = host[1:-1]
    if not host:
        host = DEFAULT_HTTP_HOST
    valid = bool(host) and not any(c.isspace() for c in host) and (bracketed or ":" not in host)
    if not valid or not port.isdigit() or not 1 <= int(port) <= 65535:
        raise ValueError(
            f"`{addr}` is not an address to listen on; use `[host]:port` like `{DEFAULT_HTTP_ADDR}` "
            "(a SOURCE belongs before `--http`, or write `--http=ADDR`)"
        )
    return host, int(port)


def is_loopback(host: str) -> bool:
    """True when only the machine itself can reach ``host`` (a loopback IP or the name `localhost`).

    >>> is_loopback("127.0.0.1"), is_loopback("localhost"), is_loopback("::1")
    (True, True, True)
    >>> is_loopback("0.0.0.0"), is_loopback("plasma.example.com")
    (False, False)
    """
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_authorized(headers: Mapping[str, str], token: str) -> bool:
    """True when ``headers`` carry ``Authorization: Bearer <token>`` (the scheme is case-insensitive).

    >>> is_authorized({"authorization": "Bearer s3cret"}, "s3cret")
    True
    >>> is_authorized({"Authorization": "BEARER s3cret"}, "s3cret")
    True
    >>> is_authorized({"authorization": "Bearer wrong"}, "s3cret")
    False
    >>> is_authorized({"authorization": "Basic s3cret"}, "s3cret")
    False
    >>> is_authorized({}, "s3cret")
    False
    """
    if not token:
        return False
    value = ""
    for key, header in headers.items():
        if key.lower() == "authorization":
            value = header
            break
    parts = value.split(None, 1)
    return len(parts) == 2 and parts[0].lower() == "bearer" and hmac.compare_digest(parts[1], token)


def create_asgi_app(session: Session, token: str | None = None):
    """The ASGI app that serves ``session`` over Streamable HTTP at ``/mcp``.

    POSTs get plain JSON-RPC responses and notifications get 202; the transport is stateless, so GET
    and DELETE are not served. With ``token``, every request must carry
    ``Authorization: Bearer <token>`` or the wrapper answers 401 before the MCP server sees it.

    >>> app = create_asgi_app(Session())
    >>> [route.path for route in app.routes]
    ['/mcp']
    >>> create_asgi_app(Session(), token="s3cret")  # doctest: +ELLIPSIS
    <plasma.mcp.http._BearerAuth object at 0x...>
    """
    from plasma.mcp.server import create_server  # local import: server.py imports this module

    app = create_server(session).streamable_http_app(
        streamable_http_path=MCP_PATH, json_response=True, stateless_http=True
    )
    app = _AcceptJson(app)
    if token is not None:
        return _BearerAuth(app, token)
    return app


async def serve_http(session: Session, host: str, port: int, token: str | None = None) -> None:
    """Serve ``session`` over Streamable HTTP at ``host:port`` until interrupted (Ctrl-C).

    >>> import anyio
    >>> async def _briefly():
    ...     async with anyio.create_task_group() as tg:
    ...         tg.start_soon(serve_http, Session(), "127.0.0.1", 0)
    ...         await anyio.sleep(0.3)
    ...         tg.cancel_scope.cancel()
    >>> anyio.run(_briefly)
    """
    app = create_asgi_app(session, token=token)
    config = uvicorn.Config(app, host=host, port=port, log_level="info", access_log=False)
    await uvicorn.Server(config).serve()


class _AcceptJson:
    """Answer 406 to POSTs whose `Accept` allows neither JSON responses nor SSE streams.

    The MCP specification has the client send `Accept: application/json, text/event-stream`. Without
    the check a web page could POST JSON-RPC to a loopback server: browser forms cannot set that
    header, so requiring it keeps cross-site requests out. The mcp 2.x transport no longer enforces
    it, so the server keeps it here.
    """

    def __init__(self, app):
        """Wrap ``app`` so POSTs without a usable `Accept` header get a 406.

        >>> _AcceptJson(None)._app is None
        True
        """
        self._app = app

    def __getattr__(self, name):
        return getattr(self._app, name)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "POST":
            accept = ""
            for key, value in scope.get("headers", []):
                if key.decode("latin-1").lower() == "accept":
                    accept = value.decode("latin-1")
                    break
            if "application/json" not in accept or "text/event-stream" not in accept:
                response = JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "error": {
                            "code": -32000,
                            "message": "send `Accept: application/json, text/event-stream` with the POST",
                        },
                    },
                    status_code=406,
                )
                await response(scope, receive, send)
                return
        await self._app(scope, receive, send)


class _BearerAuth:
    """ASGI wrapper that requires ``Authorization: Bearer <token>`` on every HTTP request."""

    def __init__(self, app, token: str):
        """Wrap ``app`` so requests without the bearer ``token`` get a 401.

        >>> _BearerAuth(None, "s3cret")._token
        's3cret'
        """
        self._app = app
        self._token = token

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers", [])}
        if is_authorized(headers, self._token):
            await self._app(scope, receive, send)
            return
        response = JSONResponse(
            {
                "jsonrpc": "2.0",
                "error": {
                    "code": -32001,
                    "message": "missing or wrong bearer token; send `Authorization: Bearer TOKEN`",
                },
            },
            status_code=401,
            headers={"WWW-Authenticate": 'Bearer realm="plasma-mcp"'},
        )
        await response(scope, receive, send)
