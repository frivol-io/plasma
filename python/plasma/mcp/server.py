"""The MCP server: a read-only `sql` tool and a `list_tables` tool over the registered files.

Run it with ``plasma mcp`` (or ``python -m plasma.mcp``) for the stdio transport: newline-delimited
JSON-RPC on stdin/stdout, so any MCP client can start it as a stdio server. Run it with
``plasma mcp --http [ADDR]`` for the Streamable HTTP transport served at ``/mcp`` (see
:mod:`plasma.mcp.http`). It needs the ``mcp`` extra: ``pip install 'blood-plasma[mcp]'``.
"""

import argparse
import os
import re
import sys

import anyio
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

import plasma
from plasma._delta import is_delta_path
from plasma.mcp.http import DEFAULT_HTTP_ADDR, is_loopback, parse_addr, serve_http
from plasma.mcp.safety import DEFAULT_MAX_BYTES, DEFAULT_MAX_ROWS, DEFAULT_MAX_SECONDS, Limits, Refused, check_path
from plasma.mcp.session import Session

INSTRUCTIONS = (
    "Read-only Plasma SQL over the files registered at startup. The `sql` tool runs one query "
    "(SELECT, VALUES, WITH or TABLE); writes and DDL are refused before execution. Results are "
    "compact tables limited in rows, bytes and seconds. The `list_tables` tool names the tables a "
    "query can use."
)

SQL_TOOL = types.Tool(
    name="sql",
    description=(
        "Run one read-only SQL query on the registered tables and return its rows, both as a compact "
        "table (text) and as structured rows (columns + rows). Only queries run: INSERT, CREATE, DROP, "
        "COPY, EXPLAIN and any other statement is refused before it reaches the engine. The result is "
        "truncated at the server's row, byte or time limit, which the response reports."
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "One SQL query: SELECT, VALUES, WITH ... SELECT, or TABLE name.",
            }
        },
        "required": ["query"],
        "additionalProperties": False,
    },
)

LIST_TABLES_TOOL = types.Tool(
    name="list_tables",
    description=(
        "List the tables this server registered (name, kind and path of each), so a `sql` query can "
        "name them in FROM."
    ),
    inputSchema={"type": "object", "properties": {}, "additionalProperties": False},
)


def create_server(session: Session) -> Server:
    """Make the MCP server that serves ``session`` over stdio.

    >>> from plasma.mcp.server import create_server
    >>> from plasma.mcp.session import Session
    >>> server = create_server(Session())
    >>> server.name
    'plasma'
    """

    async def _list_tools(ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=[SQL_TOOL, LIST_TABLES_TOOL])

    async def _call_tool(ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
        name = params.name
        args = params.arguments or {}
        if name == "sql":
            query = args.get("query")
            if not isinstance(query, str) or not query.strip():
                return _error("the `sql` tool needs a `query` string with one SQL query")
            try:
                result = session.query(query)
            except (Refused, plasma.SqlError, ImportError) as e:
                return _error(str(e))
            structured = {
                "columns": result.columns,
                "rows": result.rows,
                "num_rows": result.num_rows,
                "bytes": result.bytes,
                "truncated": result.truncated,
                "truncated_at": result.truncated_at,
            }
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=result.table)],
                structuredContent=structured,
            )
        if name == "list_tables":
            tables = [
                {"name": s.name, "path": s.path, "kind": s.kind} for s in session.sources
            ]
            if tables:
                text = "\n".join(f"{t['name']} ({t['kind']}): {t['path']}" for t in tables)
            else:
                text = "no tables registered; start `plasma mcp` with files, or with a folder that has CSV, Parquet or Delta Lake tables directly in it"
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=text)],
                structuredContent={"tables": tables},
            )
        return _error(f"unknown tool `{name}`; the tools are `sql` and `list_tables`")

    return Server(
        "plasma",
        version=plasma.__version__,
        instructions=INSTRUCTIONS,
        on_list_tools=_list_tools,
        on_call_tool=_call_tool,
    )


def parse_args(argv=None) -> argparse.Namespace:
    """Parse the arguments of `plasma mcp`.

    >>> args = parse_args(["--max-rows", "5", "orders=data/orders.parquet"])
    >>> args.max_rows, args.sources
    (5, ['orders=data/orders.parquet'])
    >>> parse_args(["--http"]).http
    '127.0.0.1:8000'
    >>> parse_args(["--http=0.0.0.0:9000", "--token", "t"]).http
    '0.0.0.0:9000'
    """
    parser = argparse.ArgumentParser(
        prog="plasma mcp",
        description="Run the Plasma MCP server: read-only SQL tools over the given files, over stdio or, with --http, over Streamable HTTP.",
    )
    parser.add_argument(
        "sources",
        nargs="*",
        metavar="SOURCE",
        help="a table to register: `path` (named after the file) or `name=path`; a Parquet file, a CSV file, or a Delta Lake folder. The `path` of any other folder registers every table directly in it",
    )
    parser.add_argument(
        "--allow",
        action="append",
        default=[],
        metavar="PATH",
        help="a directory that sources may be read from (default: the working directory); repeat to allow more",
    )
    parser.add_argument("--max-rows", type=int, default=DEFAULT_MAX_ROWS, help=f"row limit of one query result (default: {DEFAULT_MAX_ROWS})")
    parser.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES, help=f"byte limit of one query result (default: {DEFAULT_MAX_BYTES})")
    parser.add_argument("--max-seconds", type=float, default=DEFAULT_MAX_SECONDS, help=f"time limit of one query result (default: {DEFAULT_MAX_SECONDS})")
    parser.add_argument(
        "--http",
        nargs="?",
        const=DEFAULT_HTTP_ADDR,
        default=None,
        metavar="ADDR",
        help=f"serve MCP over Streamable HTTP at ADDR (`[host]:port`, default: {DEFAULT_HTTP_ADDR}) instead of stdio; sources belong before --http, or write --http=ADDR",
    )
    parser.add_argument(
        "--token",
        default=None,
        metavar="TOKEN",
        help="with --http: require `Authorization: Bearer TOKEN` on every request",
    )
    return parser.parse_args(argv)


def table_name(path: str) -> str:
    """The table name for a source given without one: the file or folder name, made SQL-safe.

    >>> table_name("data/My Orders.parquet")
    'my_orders'
    >>> table_name("2024.csv")
    't2024'
    """
    stem = os.path.basename(str(path).rstrip("/")) or "table"
    if stem.endswith(".parquet") or stem.endswith(".csv"):
        stem = stem[: -len(stem.split(".")[-1]) - 1]
    name = re.sub(r"[^a-z0-9_]", "_", stem.lower())
    if not name:
        name = "table"
    if name[0].isdigit():
        name = "t" + name
    return name


def folder_tables(folder: str) -> list[tuple[str, str]]:
    """The name and path of each table directly in ``folder``: Parquet files, CSV files and Delta Lake
    folders. If two have the same name, the later ones keep their extension in it.

    >>> import pathlib, tempfile
    >>> with tempfile.TemporaryDirectory() as d:
    ...     for name in ("orders.csv", "orders.parquet", "notes.txt"):
    ...         pathlib.Path(d, name).touch()
    ...     [name for name, _ in folder_tables(d)]
    ['orders', 'orders_parquet']
    """
    tables: dict[str, str] = {}
    for entry in sorted(os.listdir(folder)):
        path = os.path.join(folder, entry)
        if not (is_delta_path(path) or (entry.endswith((".parquet", ".csv")) and os.path.isfile(path))):
            continue
        name = table_name(entry)
        if name in tables:
            name = table_name(entry.replace(".", "_"))
        if name in tables:
            raise Refused(f"`{path}` and `{tables[name]}` would both be the table `{name}`; rename one of them")
        tables[name] = path
    return list(tables.items())


def session_from_args(args: argparse.Namespace) -> Session:
    """Build the session of a `plasma mcp` run: the limits and the tables of each SOURCE argument.

    >>> session_from_args(parse_args(["--max-rows", "7"])).limits
    Limits(max_rows=7, max_bytes=1048576, max_seconds=60.0)
    """
    session = Session(
        allow=args.allow or [os.getcwd()],
        limits=Limits(max_rows=args.max_rows, max_bytes=args.max_bytes, max_seconds=args.max_seconds),
    )
    for spec in args.sources:
        if "=" in spec:
            name, path = spec.split("=", 1)
        else:
            path = spec
            name = table_name(path)
            if check_path(path, session.allow).is_dir() and not is_delta_path(path):
                for name, path in folder_tables(path):
                    session.add_source(name, path)
                continue
        session.add_source(name, path)
    return session


def main(argv=None) -> int:
    """Run the MCP server: over stdio, or over Streamable HTTP with ``--http``, until the client stops.

    Sources outside the allowed roots are refused before the server starts, on either transport,
    as are a bad ``--http`` address and a ``--token`` without ``--http``:

    >>> main(["--allow", "/definitely/not/allowed", "/also/not/here.parquet"])
    2
    >>> main(["--http", "not an address"])
    2
    >>> main(["--token", "x"])
    2
    """
    args = parse_args(argv)
    try:
        session = session_from_args(args)
    except Refused as e:
        print(f"plasma mcp: {e}", file=sys.stderr)
        return 2
    if args.http is not None:
        try:
            host, port = parse_addr(args.http)
        except ValueError as e:
            print(f"plasma mcp: {e}", file=sys.stderr)
            return 2
        if args.token is None and not is_loopback(host):
            print(
                f"plasma mcp: listening on {host}:{port} without --token; anyone who can reach it can run queries on the allowed files",
                file=sys.stderr,
            )
        anyio.run(serve_http, session, host, port, args.token)
        return 0
    if args.token is not None:
        print("plasma mcp: --token only applies with --http", file=sys.stderr)
        return 2
    anyio.run(_serve, create_server(session))
    return 0


async def _serve(server: Server) -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def _error(message: str) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=message)],
        isError=True,
    )
