# plasma mcp

An MCP server that exposes Plasma to agents over **stdio** or **Streamable HTTP**: two tools, `sql` and
`list_tables`, speaking JSON-RPC per the [MCP specification](https://modelcontextprotocol.io/specification).

```console
$ pip install 'blood-plasma[mcp]'
$ plasma mcp --allow ./data orders=./data/orders.parquet
eyJqc29uc...        # one JSON-RPC message per line, starting with the initialize handshake
```

`python -m plasma.mcp ...` runs the same server. Point any MCP client at it as a stdio server:

```json
{
  "mcpServers": {
    "plasma": {
      "command": "plasma",
      "args": ["mcp", "--allow", "./data", "orders=./data/orders.parquet"]
    }
  }
}
```

## Streamable HTTP

For remote agents, run the same server over HTTP:

```console
$ plasma mcp --http                          # serves http://127.0.0.1:8000/mcp
$ plasma mcp --http 0.0.0.0:9000 --token s3cret orders=./data/orders.parquet
```

`--http [ADDR]` takes `[host]:port` (a bare port binds loopback; default `127.0.0.1:8000`), and serves the
[Streamable HTTP transport](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports#streamable-http)
at **`/mcp`**: the client POSTs JSON-RPC messages and gets plain JSON-RPC responses (`application/json` —
every request gets exactly one response, so no SSE stream is needed), notifications get `202 Accepted`,
and the transport is stateless (each POST is independent; GET/DELETE are not served). A client config:

```json
{
  "mcpServers": {
    "plasma": {
      "url": "http://127.0.0.1:8000/mcp"
    }
  }
}
```

One POST per message, exactly like the stdio lines:

```console
$ curl -s http://127.0.0.1:8000/mcp \
    -H 'Content-Type: application/json' \
    -H 'Accept: application/json, text/event-stream' \
    -d '{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
         "params": {"name": "sql", "arguments": {"query": "SELECT 1 AS one"}}}'
{"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "one\n---\n1"}],
 "structuredContent": {"columns": ["one"], "rows": [[1]], "num_rows": 1, "bytes": 4,
                       "truncated": false, "truncated_at": null}, "isError": false}}
```

With `--token TOKEN`, every request must carry `Authorization: Bearer TOKEN` or it gets `401` with a
`WWW-Authenticate: Bearer` header — pass it in the client config as `"headers": {"Authorization":
"Bearer s3cret"}`. Binding a non-loopback address without `--token` prints a warning, because anyone
who can reach the server can then run queries on the allowed files. The default is loopback-only, which
needs no token.

Everything else is identical to stdio: the same tools, the same read-only rules, the same limits. One
argparse note: because `--http`'s address is optional, put SOURCE arguments **before** `--http`, or write
`--http=ADDR` — `plasma mcp --http orders=x.parquet` reads `orders=x.parquet` as the address and refuses it.

## Tools

| Tool | Arguments | Returns |
|---|---|---|
| `sql` | `query` (string, one SQL statement) | the rows as a compact text table **and** as structured content `{columns, rows, num_rows, bytes, truncated, truncated_at}` |
| `list_tables` | none | the registered tables `{name, path, kind}` as text and structured content |

```json
{"jsonrpc": "2.0", "id": 4, "method": "tools/call",
 "params": {"name": "sql",
            "arguments": {"query": "SELECT city, sum(qty) AS total FROM orders GROUP BY city ORDER BY city"}}}
```

```json
{"jsonrpc": "2.0", "id": 4, "result": {
  "content": [{"type": "text", "text": "city | total\n-----+------\nLima | 5\nOslo | 5"}],
  "structuredContent": {"columns": ["city", "total"], "rows": [["Lima", 5], ["Oslo", 5]],
                        "num_rows": 2, "bytes": 48, "truncated": false, "truncated_at": null},
  "isError": false}}
```

## Safety: read-only by default

The server is **read-only**. Before a query reaches the engine, `plasma.mcp.safety.check_read_only`
refuses anything that is not a single query statement:

- only `SELECT`, `VALUES`, `WITH ... SELECT` and `TABLE name` statements run — `INSERT`, `CREATE`,
  `DROP`, `COPY`, `EXPLAIN`, `UPDATE`, `DELETE`, ... are refused with a clear error, as is a second
  statement after a `;` (the engine refuses non-queries again at the C API, as a second line);
- SQL cannot name file paths (`FROM 'x.parquet'` is a syntax error), so the only files read are the
  ones registered on the command line, and each of those must be inside an allowed root:
  `plasma mcp [--allow PATH]... SOURCE...`, defaulting to the working directory. A source outside the
  allowed roots is refused at startup, before the server starts;
- results are limited while they stream in: `--max-rows` (default 1000), `--max-bytes` (default 1 MiB)
  and `--max-seconds` (default 60). When a limit is hit the response says `truncated: true` and which
  limit (`truncated_at`), and the text table ends with a `... truncated` note.

Refusals and query errors come back as tool results with `isError: true` and a message that says what
went wrong and what to do about it.

## Sources

Each `SOURCE` argument is `path` (the table is named after the file) or `name=path`. A source is a
Parquet file (`.parquet`), a CSV file (anything else), or a Delta Lake folder (a directory with a
`_delta_log` folder), read like the file paths of `pm.sql`. The table name is lower-cased and made
SQL-safe, so `My Orders.parquet` becomes the table `my_orders`.

The path of any other folder, such as `./data`, adds every table directly in it: CSV files, Parquet files and
Delta Lake folders. It does not look in deeper folders. If two of them would get the same name, such as
`orders.csv` and `orders.parquet`, the second becomes `orders_parquet`.

## Tests

`python/tests/test_mcp.py` starts the server over stdio and speaks raw JSON-RPC to it (initialize,
`tools/list`, `tools/call`): the happy paths, every refusal, the limits, and the startup path checks.
`python/tests/test_mcp_http.py` does the same over Streamable HTTP: it spins the server on a random port of
127.0.0.1, POSTs raw JSON-RPC with httpx, runs the official MCP client against it, and checks the bearer token
and the `plasma mcp --http` process end to end. Run them with
`uv run --no-sync pytest python/tests/test_mcp.py python/tests/test_mcp_http.py`.
