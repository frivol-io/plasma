# plasma mcp

An MCP server that exposes Plasma to agents over **stdio**: two tools, `sql` and `list_tables`, speaking
newline-delimited JSON-RPC on stdin/stdout per the [MCP specification](https://modelcontextprotocol.io/specification).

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

## Tests

`python/tests/test_mcp.py` starts the server over stdio and speaks raw JSON-RPC to it (initialize,
`tools/list`, `tools/call`): the happy paths, every refusal, the limits, and the startup path checks.
Run it with `uv run --no-sync pytest python/tests/test_mcp.py`.
