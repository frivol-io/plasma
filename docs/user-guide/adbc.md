# ADBC: connecting from other tools

[ADBC](https://arrow.apache.org/adbc/) (Arrow Database Connectivity) is a standard C API for database
drivers. Tools that speak ADBC — dbt Fusion, `adbc_driver_manager` in Python, the Go, Java and .NET
bindings — can run SQL against Plasma once they load the driver library.

Plasma ships the driver as `libplasma_adbc` (`AdbcDriverInit`), built from
[`pkg/bindings/adbc`](https://github.com/frivol-io/plasma/tree/main/pkg/bindings/adbc) on top of the
stable C API (`libplasma`). See [Interop](../internals/interop.md#adbc-driver) for how it is wired.

## Build the driver

```sh
just build-adbc
# or directly:
blood build plasma.adbc --emit cdylib -o build/libplasma_adbc.dylib   # .so on Linux
```

## Query from Python

Install the driver manager and pyarrow, then point `adbc_driver_manager` at the library:

```python
from adbc_driver_manager import dbapi

with dbapi.connect(driver="build/libplasma_adbc.dylib") as conn:
    with conn.cursor() as cur:
        cur.execute("SELECT 1 + 1 AS two, 'hello' AS greeting")
        print(cur.fetchall())               # [(2, 'hello')]
        table = cur.fetch_record_batch().read_all()   # pyarrow.Table
```

`uri` is the [data directory](connections.md#the-data-directory) of the connection; it defaults to the current
directory. Both queries and the metadata calls below see the tables and views in it. Every `.parquet` file is a table:

```python
import pyarrow.parquet as pq
import pyarrow as pa

pq.write_table(pa.table({"id": [1, 2], "tag": ["x", "y"]}), "items.parquet")
```

Queries are `SELECT`s (and other statements that return rows); results stream out as an
[Arrow C Stream](https://arrow.apache.org/docs/format/CStreamInterface.html), one record batch per
morsel, so `fetch_record_batch()` reads them without loading everything at once. Statements that return
no rows — `CREATE TABLE AS`, `INSERT`, `COPY` — run through `execute_update()` on the connection's
session, and report the rows they affected:

```python
import adbc_driver_manager
import pyarrow as pa

with dbapi.connect(driver="build/libplasma_adbc.dylib", db_kwargs={"uri": "."}) as conn:
    stmt = adbc_driver_manager.AdbcStatement(conn.adbc_connection)
    stmt.set_sql_query("CREATE TABLE report AS SELECT * FROM items WHERE id > 1")
    print(stmt.execute_update())     # 2 rows written
    stmt.close()
```

## Parameterized queries

SQL parameters are `$1`, `$2`, ... (Postgres style; `?` also works and is numbered in order). Bind a
record batch — one column per parameter — and the query runs once per bound row, so `SELECT $1, $2`
with a 3-row batch answers 3 rows:

```python
import adbc_driver_manager
import pyarrow as pa

with dbapi.connect(driver="build/libplasma_adbc.dylib", db_kwargs={"uri": "."}) as conn:
    stmt = adbc_driver_manager.AdbcStatement(conn.adbc_connection)
    stmt.set_sql_query("SELECT tag FROM items WHERE id = $1")
    stmt.bind(pa.record_batch([pa.array([2], type=pa.int64())], names=["id"]))
    handle, _ = stmt.execute_query()
    table = pa.RecordBatchReader._import_from_c(handle.address).read_all()
    print(table.to_pylist())          # [{'tag': 'y'}]
    stmt.close()
```

`stmt.get_parameter_schema()` reports one nullable text field per parameter. A bound stream
(`stmt.bind_stream(reader)`) works the same way, and an `INSERT INTO t VALUES ($1, ...)` with a bound
stream appends all its rows at once. Binding fewer columns than the query has parameters is an error.

## Bulk ingest

Set the `adbc.ingest.*` options on a statement, bind the data (a batch or a stream), and execute with
no result set — `execute_update()` — to write the table (mode `create`, the default) or append to it
(`adbc.ingest.mode` = `adbc.ingest.mode.append`, `...replace`, `...create_append`):

```python
with dbapi.connect(driver="build/libplasma_adbc.dylib", db_kwargs={"uri": "."}) as conn:
    stmt = adbc_driver_manager.AdbcStatement(conn.adbc_connection)
    stmt.set_options(**{"adbc.ingest.target_table": "items2"})
    reader = pa.RecordBatchReader.from_batches(
        pa.schema([pa.field("id", pa.int64()), pa.field("tag", pa.string())]),
        [pa.record_batch([pa.array([4, 5], type=pa.int64()), pa.array(["p", "q"])], names=["id", "tag"])],
    )
    stmt.bind_stream(reader)
    print(stmt.execute_update())       # 2
    stmt.close()
```

Mode `create` writes `<uri>/<table>.parquet` (like `CREATE TABLE AS`) and fails with `ALREADY_EXISTS` if
the table exists; `append` fails with `NOT_FOUND` if it does not. The table is then visible to queries
and the metadata calls like any other table of the `uri` directory. An empty stream still creates the
table with the stream's schema and no rows.

## Connection metadata

`uri` also backs the ADBC metadata calls, which all work:

- `adbc_get_info()` / `get_info(codes)`: driver and vendor names and versions, `vendor_sql` true,
  `vendor_substrait` false, and the ADBC version of the driver (`1.1.0`); the `info_value` column is
  the dense union the ADBC spec defines, and only the requested codes come back
- `adbc_get_objects(depth=...)`: the catalog hierarchy — one catalog `plasma`, the db
  schemas that have a table or view, and their tables (with `table_type` `table` or `view`) and, at depth `all`/`columns`,
  their columns with ordinal position, SQL type name and nullability. `depth` `catalogs`,
  `db_schemas` and `tables` leave the deeper levels null, and the catalog/schema/table/column filters
  are ADBC search patterns (`%` matches any run, `_` one character)
- `adbc_get_table_schema(catalog, db_schema, table)`: the columns of a table as a `pyarrow.Schema`;
  a missing table raises with status `NOT_FOUND`
- `adbc_get_table_types()`: `table` and `view`
- `adbc_get_statistics(catalog, db_schema, table_name)`: table statistics in the ADBC statistics
  schema. The row count of every matching table is always there (exact, read from the Parquet footer
  for file tables); file tables also get per-column null count, distinct count and min/max when their
  footer has them. A filter that matches nothing returns an empty result with the full schema.
  `adbc_get_statistic_names()` lists the statistics the driver can derive
- `adbc_read_partition(...)`: `NOT_IMPLEMENTED`, cleanly — Plasma has no partitioned results

```python
with dbapi.connect(driver="build/libplasma_adbc.dylib", db_kwargs={"uri": "."}) as conn:
    print(conn.adbc_get_info()["driver_name"])              # plasma
    objects = conn.adbc_get_objects(depth="all").read_all()   # catalog plasma -> public -> items
    schema = conn.adbc_get_table_schema(None, None, "items") # pyarrow.Schema of its columns
    print(conn.adbc_get_table_types().read_all().to_pylist()) # [{'table_type': 'table'}, ...]
    stats = conn.adbc_get_statistics(table_name="items").read_all()
    for obj in stats.to_pylist():
        for s in obj["catalog_db_schemas"]:
            for stat in s["db_schema_statistics"]:
                print(stat["table_name"], stat["column_name"], stat["statistic_key"], stat["statistic_value"])
```

## Options

Options set on the database, connection or statement are stored and read back by the `get_option*`
calls (`get_option`, `get_option_bytes`, `get_option_int`, `get_option_float`); unknown keys raise
`NOT_FOUND` on both get and set. The database takes `uri` (the data directory), `username` and
`password`; the connection takes `adbc.connection.autocommit` and `adbc.connection.readonly`
(both `true`/`false`, defaulting to `true`/`false`); the statement takes the `adbc.ingest.*` keys.

## Cancel

`adbc_cancel()` on a connection or statement marks the connection's session cancelled: a statement
that starts afterwards fails with `CANCELLED` (`57014`), and a running query's result stream fails
between its batches. Cancelling while nothing runs is a no-op, and the connection stays usable.

## Errors

Failed calls raise with the ADBC status (`NOT_FOUND` for a missing table or view, `ALREADY_EXISTS`
for a create over an existing one, `CANCELLED` after a cancel) and a SQLSTATE on the error object:
`42P01` missing object, `42601` syntax error, `42703` missing column, `42P07` duplicate,
`57014` cancelled, `XX000` internal. ADBC API versions 1.0.0 and 1.1.0 are supported.

## What works today

The driver is a **skeleton** (issue #131). Supported:

- database/connection/statement lifecycle (`AdbcDatabase*`/`AdbcConnection*`/`AdbcStatement*` init, new,
  set options, release)
- `AdbcStatementSetSqlQuery` + `AdbcStatementExecuteQuery`: any row-returning statement, as an
  `ArrowArrayStream`; the query also sees the `.parquet` tables of the `uri` directory
- `AdbcStatementExecuteUpdate` (through `ExecuteQuery` with no result set): DDL and DML on the
  connection's session — `CREATE TABLE AS`, `DROP TABLE`, `INSERT`, `COPY` — with `rows_affected`
- parameter binding: `AdbcStatementBind`/`AdbcStatementBindStream` with `$n` and `?` placeholders,
  `AdbcStatementGetParameterSchema`; see above
- bulk ingest: the `adbc.ingest.*` options with a bound batch or stream, all four modes; see above
- connection metadata (`GetInfo`, `GetObjects`, `GetTableSchema`, `GetTableTypes`, `GetStatistics`,
  `GetStatisticNames`), described above; each connection holds a session on the `uri` directory, and
  closing it frees it
- options on database/connection/statement with `GetOption*`/`SetOption*`, described above
- cancel via the session, described above
- errors as `AdbcError` messages with SQLSTATE and vendor code, described above
- all scalar SQL types round-trip: booleans, all integer widths, floats, decimals, text, dates,
  timestamps (with and without time zone), intervals

Not yet (each returns `NOT_IMPLEMENTED` rather than failing silently): `ReadPartition`, partitions
(`ExecutePartitions`) and Substrait plans; and the engine-level type gaps (`TIME` literals, bit
strings, list literals).

## Testing the driver

```sh
just adbc-smoke             # builds the driver and runs a SELECT through AdbcDriverInit (ctypes) and,
                            # with adbc-driver-manager installed, through the real driver manager
just adbc-validation        # fast probe: exercises every feature area of the ADBC validation suite
                            # and prints a supported/gap table (scripts/adbc_validation.py)
just adbc-validation-suite  # runs the official adbc-drivers/validation suite (pinned in the justfile,
                            # installed with uv --with on Python 3.13) against the built driver and
                            # checks every test against tests/adbc/expectations.list
```

The last command is the upstream conformance suite, run in CI (the `adbc-validation` job in
`.github/workflows/ci.yml`) on every pull request. Each test's expected outcome — pass, fail or
skip, with the reason — is checked in at `tests/adbc/expectations.list`: a test that starts failing
fails CI as a regression, and a test that starts passing also fails CI until the file is regenerated
with `just adbc-validation-suite --update`, so newly covered behaviour gets noticed.
`tests/adbc/` holds the driver-specific wiring (the quirks in `plasma.py`, query overrides in
`queries/`); `scripts/adbc_validation_suite.py` is the runner that builds the driver, runs the
suite through `adbc_driver_manager`, and compares against the expectations file.
