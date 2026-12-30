"""Tests for the MCP server over Streamable HTTP: raw JSON-RPC POSTs against a server on a random port."""

import json
import signal
import socket
import subprocess
import sys
import threading
import time

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import uvicorn

from plasma.mcp.http import MCP_PATH, create_asgi_app, is_authorized, is_loopback, parse_addr
from plasma.mcp.safety import Limits
from plasma.mcp.session import Session

PROTOCOL_VERSION = "2025-06-18"
JSON_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


class HttpServer:
    """One MCP-over-HTTP server in a thread, on an ephemeral port of 127.0.0.1."""

    def __init__(self, app):
        config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error", access_log=False)
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 15
        while not self.server.started:
            assert self.thread.is_alive(), "server thread died at startup"
            assert time.monotonic() < deadline, "server did not start in 15s"
            time.sleep(0.02)
        self.port = self.server.servers[0].sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}{MCP_PATH}"

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=15)
        assert not self.thread.is_alive(), "server thread did not stop"

    def post(self, message, headers=None, token=None):
        headers = {**JSON_HEADERS, **(headers or {})}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        return httpx.post(self.url, content=json.dumps(message), headers=headers, timeout=30)

    def request(self, method, params=None, **kwargs):
        return self.post({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, **kwargs)

    def initialize(self, **kwargs):
        return self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "0"},
            },
            **kwargs,
        )

    def call(self, name, arguments, **kwargs):
        response = self.request("tools/call", {"name": name, "arguments": arguments}, **kwargs)
        assert response.status_code == 200, response.text
        return response.json()["result"]


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("data")
    pq.write_table(pa.table({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]}), d / "orders.parquet")
    (d / "notes.csv").write_text("id,txt\n1,hello\n2,world\n")
    return d


def make_session(data_dir, limits=None) -> Session:
    session = Session(allow=[data_dir], limits=limits)
    session.add_source("orders", data_dir / "orders.parquet")
    session.add_source("notes", data_dir / "notes.csv")
    return session


@pytest.fixture(scope="module")
def http(data_dir):
    server = HttpServer(create_asgi_app(make_session(data_dir)))
    yield server
    server.stop()


@pytest.fixture(scope="module")
def limited(data_dir):
    server = HttpServer(create_asgi_app(make_session(data_dir, Limits(max_rows=2))))
    yield server
    server.stop()


@pytest.fixture(scope="module")
def authed(data_dir):
    server = HttpServer(create_asgi_app(make_session(data_dir), token="s3cret"))
    yield server
    server.stop()


# The address and token helpers, without a server.


@pytest.mark.parametrize(
    "addr, expected",
    [
        ("8000", ("127.0.0.1", 8000)),
        (":9000", ("127.0.0.1", 9000)),
        ("127.0.0.1:8000", ("127.0.0.1", 8000)),
        ("0.0.0.0:8000", ("0.0.0.0", 8000)),
        ("localhost:8080", ("localhost", 8080)),
        ("[::1]:8000", ("::1", 8000)),
    ],
)
def test_parse_addr(addr, expected):
    assert parse_addr(addr) == expected


@pytest.mark.parametrize(
    "addr",
    ["", "orders=x.parquet", "127.0.0.1:", "127.0.0.1:0", "127.0.0.1:99999", "::1", "two words:80"],
)
def test_parse_addr_refuses_non_addresses(addr):
    with pytest.raises(ValueError, match="not an address to listen on"):
        parse_addr(addr)


def test_is_loopback():
    assert is_loopback("127.0.0.1") and is_loopback("::1") and is_loopback("LOCALHOST")
    assert not is_loopback("0.0.0.0") and not is_loopback("example.com")


def test_is_authorized_checks_the_bearer_token():
    assert is_authorized({"authorization": "Bearer s3cret"}, "s3cret")
    assert not is_authorized({"authorization": "Bearer nope"}, "s3cret")
    assert not is_authorized({}, "s3cret")


# The server over HTTP, with raw JSON-RPC POSTs.


@pytest.mark.own_memory_limit
class TestHttpServer:
    def test_initialize_reports_the_server(self, http):
        response = http.initialize()
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/json")
        result = response.json()["result"]
        assert result["serverInfo"]["name"] == "plasma"
        assert "tools" in result["capabilities"]
        assert result["protocolVersion"] in {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}

    def test_a_notification_is_accepted(self, http):
        response = http.post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert response.status_code == 202
        assert not response.content

    def test_tools_list_has_sql_and_list_tables(self, http):
        response = http.request("tools/list")
        tools = {tool["name"]: tool for tool in response.json()["result"]["tools"]}
        assert set(tools) == {"sql", "list_tables"}
        assert tools["sql"]["inputSchema"]["required"] == ["query"]

    def test_sql_runs_a_query_and_returns_rows_and_a_table(self, http):
        result = http.call("sql", {"query": "SELECT 1 AS one, 'a' AS letter"})
        assert not result.get("isError", False)
        structured = result["structuredContent"]
        assert structured["columns"] == ["one", "letter"]
        assert structured["rows"] == [[1, "a"]]
        assert structured["truncated"] is False
        text = result["content"][0]["text"]
        assert "one" in text and "a" in text

    def test_sql_queries_a_registered_parquet_file(self, http):
        result = http.call(
            "sql",
            {"query": "SELECT city, sum(qty) AS total FROM orders GROUP BY city ORDER BY city"},
        )
        assert result["structuredContent"]["rows"] == [["Lima", 5], ["Oslo", 5]]
        assert "Lima" in result["content"][0]["text"]

    def test_sql_queries_a_registered_csv_file(self, http):
        result = http.call("sql", {"query": "SELECT count(*) AS n FROM notes"})
        assert result["structuredContent"]["rows"] == [[2]]

    def test_list_tables_names_the_sources(self, http, data_dir):
        result = http.call("list_tables", {})
        tables = result["structuredContent"]["tables"]
        assert tables == [
            {"name": "orders", "path": str((data_dir / "orders.parquet").resolve()), "kind": "parquet"},
            {"name": "notes", "path": str((data_dir / "notes.csv").resolve()), "kind": "csv"},
        ]

    @pytest.mark.parametrize(
        "query",
        [
            "INSERT INTO orders VALUES ('x', 1)",
            "CREATE TABLE t AS SELECT 1",
            "DROP VIEW v",
            "COPY orders TO '/tmp/x.csv'",
            "EXPLAIN SELECT 1",
            "DELETE FROM orders",
            "SELECT 1; DROP VIEW v",
        ],
    )
    def test_sql_refuses_writes_and_ddl_before_execution(self, http, query):
        result = http.call("sql", {"query": query})
        assert result["isError"] is True
        assert "read-only server" in result["content"][0]["text"]
        assert "structuredContent" not in result

    def test_sql_reports_an_unknown_table(self, http):
        result = http.call("sql", {"query": "SELECT * FROM nowhere"})
        assert result["isError"] is True
        assert "does not exist" in result["content"][0]["text"]

    def test_sql_reports_an_unknown_tool(self, http):
        result = http.call("nope", {})
        assert result["isError"] is True
        assert "unknown tool" in result["content"][0]["text"]

    def test_the_row_limit_truncates_the_result(self, limited):
        result = limited.call("sql", {"query": "SELECT qty FROM orders ORDER BY qty"})
        structured = result["structuredContent"]
        assert structured["rows"] == [[2], [3]]
        assert structured["truncated"] is True
        assert structured["truncated_at"] == "rows"
        assert "truncated at the rows limit" in result["content"][0]["text"]

    def test_a_post_without_json_accept_is_not_acceptable(self, http):
        response = httpx.post(
            http.url,
            content=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
            headers={"Content-Type": "application/json"},  # no Accept: application/json
            timeout=30,
        )
        assert response.status_code == 406

    def test_a_post_that_is_not_json_is_a_bad_request(self, http):
        response = httpx.post(http.url, content=b"{not json", headers=JSON_HEADERS, timeout=30)
        assert response.status_code == 400
        assert "error" in response.json()

    def test_get_is_not_served(self, http):
        response = httpx.get(http.url, headers={"Accept": "text/event-stream"}, timeout=30)
        assert response.status_code == 405

    def test_an_unknown_path_is_not_found(self, http):
        response = httpx.post(f"http://127.0.0.1:{http.port}/nope", content=b"{}", headers=JSON_HEADERS, timeout=30)
        assert response.status_code == 404


@pytest.mark.own_memory_limit
class TestBearerToken:
    def test_a_request_without_a_token_is_unauthorized(self, authed):
        response = authed.initialize()
        assert response.status_code == 401
        assert response.headers["www-authenticate"].startswith("Bearer")
        assert "bearer token" in response.json()["error"]["message"]

    def test_a_request_with_a_wrong_token_is_unauthorized(self, authed):
        response = authed.initialize(token="wrong")
        assert response.status_code == 401

    def test_a_request_with_the_token_reaches_the_server(self, authed):
        response = authed.initialize(token="s3cret")
        assert response.status_code == 200
        assert response.json()["result"]["serverInfo"]["name"] == "plasma"
        result = authed.call("sql", {"query": "SELECT sum(qty) AS total FROM orders"}, token="s3cret")
        assert result["structuredContent"]["rows"] == [[10]]


# The official MCP client against the HTTP server.


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.own_memory_limit
async def test_the_official_mcp_client_can_query_the_server(http):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with streamable_http_client(http.url) as (read_stream, write_stream, _get_session_id):
        async with ClientSession(read_stream, write_stream) as session:
            init = await session.initialize()
            assert init.serverInfo.name == "plasma"
            tools = await session.list_tools()
            assert {tool.name for tool in tools.tools} == {"sql", "list_tables"}
            result = await session.call_tool(
                "sql", {"query": "SELECT city, sum(qty) AS total FROM orders GROUP BY city ORDER BY city"}
            )
            assert not result.isError
            assert result.structuredContent["rows"] == [["Lima", 5], ["Oslo", 5]]
            refused = await session.call_tool("sql", {"query": "DROP VIEW v"})
            assert refused.isError


# `plasma mcp --http` as a process: the CLI end to end.


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for_server(url, token=None, timeout=30):
    headers = dict(JSON_HEADERS)
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            response = httpx.post(
                url,
                content=json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": PROTOCOL_VERSION,
                            "capabilities": {},
                            "clientInfo": {"name": "pytest", "version": "0"},
                        },
                    }
                ),
                headers=headers,
                timeout=2,
            )
            if response.status_code == 200:
                return response
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise AssertionError(f"the server did not come up at {url}")


@pytest.mark.own_memory_limit
def test_main_http_serves_on_the_given_port(data_dir):
    port = free_port()
    proc = subprocess.Popen(
        [
            sys.executable, "-m", "plasma.mcp",
            "--http", f"127.0.0.1:{port}",
            "--allow", str(data_dir),
            f"orders={data_dir}/orders.parquet",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=data_dir,
    )
    try:
        url = f"http://127.0.0.1:{port}{MCP_PATH}"
        response = wait_for_server(url)
        assert response.json()["result"]["serverInfo"]["name"] == "plasma"
        call = httpx.post(
            url,
            content=json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "sql", "arguments": {"query": "SELECT count(*) AS n FROM orders"}},
                }
            ),
            headers=JSON_HEADERS,
            timeout=30,
        )
        assert call.json()["result"]["structuredContent"]["rows"] == [[3]]
    finally:
        proc.terminate()
        proc.wait(timeout=30)
    # uvicorn shuts down gracefully on SIGTERM, then re-raises the signal, so -15 is the clean exit
    assert proc.returncode in (0, -signal.SIGTERM)


def test_main_http_with_token_requires_the_bearer_token(data_dir):
    port = free_port()
    proc = subprocess.Popen(
        [
            sys.executable, "-m", "plasma.mcp",
            "--http", f"127.0.0.1:{port}", "--token", "s3cret",
            "--allow", str(data_dir),
            f"orders={data_dir}/orders.parquet",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=data_dir,
    )
    try:
        url = f"http://127.0.0.1:{port}{MCP_PATH}"
        wait_for_server(url, token="s3cret")
        unauth = httpx.post(
            url,
            content=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
            headers=JSON_HEADERS,
            timeout=30,
        )
        assert unauth.status_code == 401
        assert unauth.headers["www-authenticate"].startswith("Bearer")
        authed = httpx.post(
            url,
            content=json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "sql", "arguments": {"query": "SELECT count(*) AS n FROM orders"}},
                }
            ),
            headers={**JSON_HEADERS, "Authorization": "Bearer s3cret"},
            timeout=30,
        )
        assert authed.status_code == 200
        assert authed.json()["result"]["structuredContent"]["rows"] == [[3]]
    finally:
        proc.terminate()
        proc.wait(timeout=30)


def test_main_http_refuses_a_bad_address(data_dir):
    completed = subprocess.run(
        [sys.executable, "-m", "plasma.mcp", "--http", "bogus", "--allow", str(data_dir)],
        input="",
        capture_output=True,
        text=True,
        timeout=60,
        cwd=data_dir,
    )
    assert completed.returncode == 2
    assert "not an address to listen on" in completed.stderr


def test_main_http_refuses_a_source_outside_the_allowlist(data_dir, tmp_path):
    outside = tmp_path / "outside.parquet"
    pq.write_table(pa.table({"a": [1]}), outside)
    completed = subprocess.run(
        [
            sys.executable, "-m", "plasma.mcp",
            "--http", f"127.0.0.1:{free_port()}",
            "--allow", str(data_dir), f"orders={outside}",
        ],
        input="",
        capture_output=True,
        text=True,
        timeout=60,
        cwd=data_dir,
    )
    assert completed.returncode == 2
    assert "outside the allowed roots" in completed.stderr


def test_main_refuses_token_without_http(data_dir):
    completed = subprocess.run(
        [sys.executable, "-m", "plasma.mcp", "--token", "x", "--allow", str(data_dir)],
        input="",
        capture_output=True,
        text=True,
        timeout=60,
        cwd=data_dir,
    )
    assert completed.returncode == 2
    assert "--token only applies with --http" in completed.stderr


def test_main_http_help_mentions_the_http_mode():
    completed = subprocess.run(
        [sys.executable, "-m", "plasma.mcp", "--help"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0
    assert "--http" in completed.stdout
    assert "--token" in completed.stdout
