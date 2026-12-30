# Using Plasma from agents

`plasma mcp` starts an MCP server that lets an agent query your files with SQL. The server only reads: it
cannot change or write files.

## Install

```sh
pip install 'blood-plasma[mcp]'
```

## Claude Code

The plugin adds the server and a skill that teaches Claude the Python API. `plasma` must be on your `PATH`.
In Claude Code, run:

```text
/plugin marketplace add frivol-io/plasma
/plugin install plasma@plasma
```

It asks for the folder with your data. Claude can then query every CSV file, Parquet file and Delta Lake table
directly in that folder. If you leave it empty, it uses the folder you start Claude Code in. To
change it later, run `/plugin configure plasma@plasma`.

## Connect an agent on the same computer

Add the server to the settings of your MCP client:

```json
{
  "mcpServers": {
    "plasma": {
      "command": "plasma",
      "args": [
        "mcp",
        "--allow", "./data",
        "orders=./data/orders.parquet",
        "events=./data/events"
      ]
    }
  }
}
```

- `--allow` is a folder the server may read from. Leave it out to allow the working directory.
- `orders=./data/orders.parquet` makes the file available as the table `orders`. With only a path, the table
  gets the name of the file. It can be a Parquet file, a CSV file or the folder of a Delta Lake table.
- `./data` adds every table directly in that folder.

## Connect an agent over HTTP

Start the server with `--http` at the end. It then uses `127.0.0.1:8000`, which only your own computer can reach:

```sh
plasma mcp orders=./data/orders.parquet --http
```

Then give the client the URL:

```json
{
  "mcpServers": {
    "plasma": {
      "url": "http://127.0.0.1:8000/mcp"
    }
  }
}
```

To let other computers connect, set an address and a token:

```sh
plasma mcp orders=./data/orders.parquet \
    --http 0.0.0.0:9000 --token s3cret
```

Clients must then send the header `Authorization: Bearer s3cret`, or they get a `401`.

## Tools

| Tool | What it does |
|---|---|
| `sql` | Runs one query and returns the rows, as a text table and as structured content |
| `list_tables` | Lists the tables with their name, kind and path |

`sql` runs `SELECT`, `VALUES`, `WITH ... SELECT` and `TABLE name`. It refuses anything else with an error that
says why.

## Safety and limits

- A query cannot name a file. The agent can read only the tables you listed.
- Every file must be inside a folder you allowed. If not, the server does not start and says why.
- Each result has limits. If one is reached, the answer says which.

| Option | Default |
|---|---|
| `--max-rows` | 1000 rows |
| `--max-bytes` | 1 MiB |
| `--max-seconds` | 60 seconds |

If a query fails, the tool result has `isError: true` and a message that says what to do.

The [README of the server](https://github.com/frivol-io/plasma/blob/main/python/plasma/mcp/README.md) has the
full reference. The check that allows only queries is also available from Python:

```{doctest}
>>> from plasma.mcp.safety import check_read_only
>>> check_read_only("SELECT 1")
'SELECT'
```
