"""Tests for the MCP server over stdio: raw JSON-RPC against a `python -m plasma.mcp` process."""

import json
import subprocess
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from plasma.mcp.server import parse_args, session_from_args
from plasma.mcp.safety import Limits, Refused, check_path, check_read_only, render_table
from plasma.mcp.session import Session

PROTOCOL_VERSION = "2025-06-18"


class StdioServer:
    """One `python -m plasma.mcp` process, spoken to with newline-delimited JSON-RPC messages."""

    def __init__(self, *args, cwd=None):
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "plasma.mcp", *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            cwd=cwd,
        )
        self._next_id = 0

    def _send(self, message):
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()

    def request(self, method, params=None):
        self._next_id += 1
        self._send({"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params or {}})
        while True:
            line = self.proc.stdout.readline()
            assert line, f"server closed stdout (exit code {self.proc.poll()})"
            message = json.loads(line)
            if message.get("id") == self._next_id:
                return message

    def notify(self, method, params=None):
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def initialize(self):
        response = self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "0"},
            },
        )
        self.notify("notifications/initialized")
        return response

    def tools(self):
        return self.request("tools/list")["result"]["tools"]

    def call(self, name, arguments):
        return self.request("tools/call", {"name": name, "arguments": arguments})["result"]

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=30)
        assert self.proc.returncode == 0


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("data")
    pq.write_table(pa.table({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]}), d / "orders.parquet")
    (d / "notes.csv").write_text("id,txt\n1,hello\n2,world\n")
    return d


@pytest.fixture(scope="module")
def mcp(data_dir):
    server = StdioServer(
        "--allow", str(data_dir),
        f"orders={data_dir}/orders.parquet",
        f"notes={data_dir}/notes.csv",
        cwd=data_dir,
    )
    server.initialize()
    yield server
    server.close()


@pytest.fixture(scope="module")
def limited(data_dir):
    server = StdioServer(
        "--allow", str(data_dir), "--max-rows", "2",
        f"orders={data_dir}/orders.parquet",
        cwd=data_dir,
    )
    server.initialize()
    yield server
    server.close()


@pytest.fixture(scope="module")
def tiny(data_dir):
    server = StdioServer(
        "--allow", str(data_dir), "--max-bytes", "1", "--max-seconds", "0",
        f"orders={data_dir}/orders.parquet",
        cwd=data_dir,
    )
    server.initialize()
    yield server
    server.close()


# The read-only allowlist and the path allowlist, without a server.


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 1",
        "select 1",
        "VALUES (1, 2), (3, 4)",
        "WITH x AS (SELECT 1 AS a) SELECT * FROM x",
        "TABLE orders",
        "(SELECT 1) UNION ALL (SELECT 2)",
        "SELECT 'insert into t' FROM t -- drop table t",
        "/* block comment */ SELECT 1;",
        'SELECT * FROM "Drop"',
    ],
)
def test_check_read_only_allows_queries(query):
    assert check_read_only(query) in {"SELECT", "VALUES", "WITH", "TABLE", "("}


@pytest.mark.parametrize(
    "query",
    [
        "INSERT INTO orders VALUES ('x', 1)",
        "CREATE TABLE t AS SELECT 1",
        "CREATE VIEW v AS SELECT 1",
        "CREATE OR REPLACE VIEW v AS SELECT 1",
        "DROP VIEW v",
        "COPY orders TO '/tmp/x.csv'",
        "COPY orders FROM '/tmp/x.csv'",
        "EXPLAIN SELECT 1",
        "EXPLAIN ANALYZE SELECT 1",
        "DELETE FROM orders",
        "UPDATE orders SET qty = 0",
        "SELECT 1; DROP VIEW v",
        "WITH x AS (SELECT 1) INSERT INTO orders SELECT * FROM x",
        "",
        "-- only a comment",
    ],
)
def test_check_read_only_refuses_writes_and_second_statements(query):
    with pytest.raises(Refused, match="read-only server"):
        check_read_only(query)


def test_check_path_allows_only_inside_the_allowed_roots(tmp_path):
    inside = tmp_path / "sub" / "t.parquet"
    assert check_path(inside, [tmp_path]) == inside.resolve()
    with pytest.raises(Refused, match="outside the allowed roots"):
        check_path(tmp_path.parent / "elsewhere.parquet", [tmp_path])


def test_render_table_caps_the_text():
    text, truncated = render_table(["a"], [[i] for i in range(1000)], 200)
    assert truncated
    assert len(text) < 400
    text, truncated = render_table(["a", "b"], [[1, "x"]], 10_000)
    assert not truncated
    assert text.splitlines()[0] == "a | b"


def test_session_query_runs_and_limits_rows(data_dir):
    session = Session(allow=[data_dir], limits=Limits(max_rows=2))
    session.add_source("orders", data_dir / "orders.parquet")
    result = session.query("SELECT qty FROM orders ORDER BY qty")
    assert result.columns == ["qty"]
    assert result.rows == [[2], [3]]
    assert result.truncated and result.truncated_at == "rows"
    assert "truncated at the rows limit" in result.table


def test_session_query_refuses_writes_before_running(data_dir):
    session = Session(allow=[data_dir])
    session.add_source("orders", data_dir / "orders.parquet")
    with pytest.raises(Refused, match="read-only server"):
        session.query("INSERT INTO orders VALUES ('x', 1)")


def test_session_query_reports_unknown_tables(data_dir):
    session = Session(allow=[data_dir])
    with pytest.raises(Exception, match="does not exist"):
        session.query("SELECT * FROM nowhere")
    session.add_source("orders", data_dir / "orders.parquet")
    with pytest.raises(Exception, match="table ordres does not exist; the tables here are orders$"):
        session.query("SELECT * FROM ordres")


def test_session_refuses_paths_outside_the_allowlist(data_dir, tmp_path):
    session = Session(allow=[data_dir])
    with pytest.raises(Refused, match="outside the allowed roots"):
        session.add_source("secret", tmp_path / "secret.parquet")
    with pytest.raises(Refused, match="does not exist"):
        session.add_source("missing", data_dir / "missing.parquet")


# The server over stdio, with raw JSON-RPC messages.


@pytest.mark.own_memory_limit
class TestStdioServer:
    def test_initialize_reports_the_server(self, mcp):
        response = mcp.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "0"},
            },
        )
        result = response["result"]
        assert result["serverInfo"]["name"] == "plasma"
        assert "tools" in result["capabilities"]
        assert result["protocolVersion"] in {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}

    def test_tools_list_has_sql_and_list_tables(self, mcp):
        tools = {tool["name"]: tool for tool in mcp.tools()}
        assert set(tools) == {"sql", "list_tables"}
        assert tools["sql"]["inputSchema"]["required"] == ["query"]
        assert tools["sql"]["inputSchema"]["properties"]["query"]["type"] == "string"
        assert tools["list_tables"]["inputSchema"]["type"] == "object"

    def test_sql_runs_a_query_and_returns_rows_and_a_table(self, mcp):
        result = mcp.call("sql", {"query": "SELECT 1 AS one, 'a' AS letter"})
        assert not result.get("isError", False)
        structured = result["structuredContent"]
        assert structured["columns"] == ["one", "letter"]
        assert structured["rows"] == [[1, "a"]]
        assert structured["num_rows"] == 1
        assert structured["truncated"] is False
        assert structured["truncated_at"] is None
        text = result["content"][0]["text"]
        assert "one" in text and "letter" in text and "1" in text and "a" in text

    def test_sql_queries_a_registered_parquet_file(self, mcp):
        result = mcp.call(
            "sql",
            {"query": "SELECT city, sum(qty) AS total FROM orders GROUP BY city ORDER BY city"},
        )
        assert result["structuredContent"]["rows"] == [["Lima", 5], ["Oslo", 5]]
        assert "Lima" in result["content"][0]["text"]

    def test_sql_queries_a_registered_csv_file(self, mcp):
        result = mcp.call("sql", {"query": "SELECT count(*) AS n FROM notes"})
        assert result["structuredContent"]["rows"] == [[2]]

    def test_sql_supports_with_and_values(self, mcp):
        result = mcp.call(
            "sql",
            {"query": "WITH t AS (VALUES (1), (2)) SELECT sum(column1) AS s FROM t"},
        )
        assert result["structuredContent"]["rows"] == [[3]]

    def test_list_tables_names_the_sources(self, mcp, data_dir):
        result = mcp.call("list_tables", {})
        tables = result["structuredContent"]["tables"]
        assert tables == [
            {"name": "orders", "path": str((data_dir / "orders.parquet").resolve()), "kind": "parquet"},
            {"name": "notes", "path": str((data_dir / "notes.csv").resolve()), "kind": "csv"},
        ]
        assert "orders (parquet)" in result["content"][0]["text"]

    @pytest.mark.parametrize(
        "query",
        [
            "INSERT INTO orders VALUES ('x', 1)",
            "CREATE TABLE t AS SELECT 1",
            "CREATE VIEW v AS SELECT 1",
            "DROP VIEW v",
            "COPY orders TO '/tmp/x.csv'",
            "EXPLAIN SELECT 1",
            "DELETE FROM orders",
            "SELECT 1; DROP VIEW v",
            "WITH x AS (SELECT 1) INSERT INTO orders SELECT * FROM x",
        ],
    )
    def test_sql_refuses_writes_and_ddl_before_execution(self, mcp, query):
        result = mcp.call("sql", {"query": query})
        assert result["isError"] is True
        assert "read-only server" in result["content"][0]["text"]
        assert "structuredContent" not in result

    def test_sql_reports_an_unknown_table(self, mcp):
        result = mcp.call("sql", {"query": "SELECT * FROM nowhere"})
        assert result["isError"] is True
        assert "does not exist" in result["content"][0]["text"]

    def test_sql_reports_a_missing_query_argument(self, mcp):
        response = mcp.request("tools/call", {"name": "sql", "arguments": {}})
        assert "query" in response["result"]["content"][0]["text"]

    def test_sql_reports_an_unknown_tool(self, mcp):
        result = mcp.call("nope", {})
        assert result["isError"] is True
        assert "unknown tool" in result["content"][0]["text"]

    def test_the_row_limit_truncates_the_result(self, limited):
        result = limited.call("sql", {"query": "SELECT qty FROM orders ORDER BY qty"})
        structured = result["structuredContent"]
        assert structured["rows"] == [[2], [3]]
        assert structured["num_rows"] == 2
        assert structured["truncated"] is True
        assert structured["truncated_at"] == "rows"
        assert "truncated at the rows limit" in result["content"][0]["text"]

    def test_the_byte_and_time_limits_truncate_the_result(self, tiny):
        result = tiny.call("sql", {"query": "SELECT qty FROM orders"})
        structured = result["structuredContent"]
        assert structured["truncated"] is True
        assert structured["truncated_at"] in {"bytes", "seconds"}
        assert structured["rows"] == []

    def test_a_source_outside_the_allowlist_is_refused_at_startup(self, data_dir, tmp_path):
        outside = tmp_path / "outside.parquet"
        pq.write_table(pa.table({"a": [1]}), outside)
        completed = subprocess.run(
            [
                sys.executable, "-m", "plasma.mcp",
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

    def test_a_missing_source_file_is_refused_at_startup(self, data_dir):
        completed = subprocess.run(
            [
                sys.executable, "-m", "plasma.mcp",
                "--allow", str(data_dir), f"orders={data_dir}/missing.parquet",
            ],
            input="",
            capture_output=True,
            text=True,
            timeout=60,
            cwd=data_dir,
        )
        assert completed.returncode == 2
        assert "does not exist" in completed.stderr

    def test_help_exits_successfully(self):
        completed = subprocess.run(
            [sys.executable, "-m", "plasma.mcp", "--help"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert completed.returncode == 0
        assert "usage: plasma mcp" in completed.stdout
        assert "--max-rows" in completed.stdout


def folder_session(folder, *specs):
    return session_from_args(parse_args(["--allow", str(folder), *(specs or [str(folder)])]))


def test_a_folder_adds_the_tables_directly_in_it(tmp_path):
    (tmp_path / "orders.csv").write_text("qty\n1\n2\n")
    pq.write_table(pa.table({"qty": [3]}), tmp_path / "orders.parquet")
    (tmp_path / "notes.txt").write_text("not a table")
    (tmp_path / "deeper").mkdir()
    (tmp_path / "deeper" / "hidden.csv").write_text("a\n1\n")
    (tmp_path / "events" / "_delta_log").mkdir(parents=True)
    session = folder_session(tmp_path)
    assert [(s.name, s.kind) for s in session.sources] == [
        ("events", "delta"),
        ("orders", "csv"),
        ("orders_parquet", "parquet"),
    ]
    assert session.query("SELECT sum(qty) AS n FROM orders").rows == [[3]]
    assert session.query("SELECT sum(qty) AS n FROM orders_parquet").rows == [[3]]


def test_an_empty_folder_adds_no_tables(tmp_path):
    assert folder_session(tmp_path).sources == []


def test_folders_are_refused_when_named_outside_or_ambiguous(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    with pytest.raises(Refused, match="without a name"):
        folder_session(data, f"t={data}")
    with pytest.raises(Refused, match="outside the allowed roots"):
        folder_session(data, str(tmp_path))
    for name in ("a b.csv", "a_b.csv", "a-b.csv"):
        (data / name).write_text("x\n1\n")
    with pytest.raises(Refused, match="rename one of them"):
        folder_session(data)


ROOT = Path(__file__).parents[2]


def test_the_claude_code_plugin_starts_the_server(tmp_path):
    marketplace = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())
    folder = ROOT / marketplace["plugins"][0]["source"]
    assert (folder / "SKILL.md").exists()
    plugin = json.loads((folder / ".claude-plugin/plugin.json").read_text())
    assert plugin["name"] == marketplace["plugins"][0]["name"]
    server = plugin["mcpServers"]["plasma"]
    assert (server["command"], server["args"][0]) == ("plasma", "mcp")
    (tmp_path / "orders.csv").write_text("qty\n1\n")
    args = [a.replace("${user_config.data}", plugin["userConfig"]["data"]["default"]) for a in server["args"][1:]]
    process = StdioServer(*args, cwd=tmp_path)
    process.initialize()
    assert process.call("sql", {"query": "SELECT qty FROM orders"})["structuredContent"]["rows"] == [[1]]
    process.close()
