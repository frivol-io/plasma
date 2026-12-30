# Using Plasma from agents

`plasma mcp` (installed from the `mcp` extra of `blood-plasma`) runs Plasma as an MCP server over stdio:
an agent gets two tools, `sql` and `list_tables`, and queries local files with SQL. The server is
read-only: it runs queries only, never writes or DDL, and caps every result.

```console
$ pip install 'blood-plasma[mcp]'
```

Register an MCP client with a stdio server that gets the files to query and the directories it may read
from (default: the working directory):

```json
{
  "mcpServers": {
    "plasma": {
      "command": "plasma",
      "args": ["mcp", "--allow", "./data", "orders=./data/orders.parquet", "events=./data/events"]
    }
  }
}
```

Each `SOURCE` argument is `name=path` or just `path` (the table is named after the file): a Parquet
file, a CSV file, or a Delta Lake folder. `python -m plasma.mcp ...` runs the same server. The full
reference, including an example JSON-RPC session, is the README of `python/plasma/mcp/` in the
repository.

## Tools

- `sql` takes one `query` string and returns its rows twice: as a compact text table and as structured
  content (`columns`, `rows`, `num_rows`, `bytes`, `truncated`, `truncated_at`). Only queries run —
  `SELECT`, `VALUES`, `WITH ... SELECT`, `TABLE name`; anything else (`INSERT`, `CREATE`, `DROP`,
  `COPY`, `EXPLAIN`, a second statement after `;`) is refused before it reaches the engine with a clear
  error.
- `list_tables` lists the registered tables with their name, kind (`parquet`, `csv` or `delta`) and
  path, so the agent knows what to put in `FROM`.

## Safety and limits

The server is read-only by default and stays that way:

- the statement allowlist is enforced **before** execution (the C API refuses non-queries again as a
  second line), and SQL text cannot name file paths, so the only files read are the registered ones;
- every source must be inside an allowed root (`--allow PATH`, repeatable, default the working
  directory); anything outside is refused at startup with the reason;
- every result is limited while it streams in: `--max-rows` (default 1000), `--max-bytes`
  (default 1 MiB), `--max-seconds` (default 60). A truncated response says which limit was hit.

Errors come back as MCP tool results with `isError: true` and a message that says what went wrong and
what to do about it.

```{doctest}
>>> from plasma.mcp.safety import check_read_only
>>> check_read_only("SELECT 1")
'SELECT'
```
