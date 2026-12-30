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

`uri` is the data directory of the connection; it defaults to the current directory. Every
`.parquet` file directly in it is a table of the connection, named after the file, so both queries
and the metadata calls below see it:

```python
import pyarrow.parquet as pq
import pyarrow as pa

pq.write_table(pa.table({"id": [1, 2], "tag": ["x", "y"]}), "items.parquet")
```

Queries are `SELECT`s (and other statements that return rows); results stream out as an
[Arrow C Stream](https://arrow.apache.org/docs/format/CStreamInterface.html), one record batch per
morsel, so `fetch_record_batch()` reads them without loading everything at once.

## Connection metadata

`uri` also backs the ADBC metadata calls, which all work:

- `adbc_get_info()` / `get_info(codes)`: driver and vendor names and versions, `vendor_sql` true,
  `vendor_substrait` false, and the ADBC version of the driver (`1.1.0`); the `info_value` column is
  the dense union the ADBC spec defines, and only the requested codes come back
- `adbc_get_objects(depth=...)`: the catalog hierarchy — one catalog `plasma`, the db schema
  `public`, and its tables (with `table_type` `table` or `view`) and, at depth `all`/`columns`,
  their columns with ordinal position, SQL type name and nullability. `depth` `catalogs`,
  `db_schemas` and `tables` leave the deeper levels null, and the catalog/schema/table/column filters
  are ADBC search patterns (`%` matches any run, `_` one character)
- `adbc_get_table_schema(catalog, db_schema, table)`: the columns of a table as a `pyarrow.Schema`;
  a missing table raises with status `NOT_FOUND`
- `adbc_get_table_types()`: `table` and `view`

```python
with dbapi.connect(driver="build/libplasma_adbc.dylib", db_kwargs={"uri": "."}) as conn:
    print(conn.adbc_get_info()["driver_name"])              # plasma
    objects = conn.adbc_get_objects(depth="all").read_all()   # catalog plasma -> public -> items
    schema = conn.adbc_get_table_schema(None, None, "items") # pyarrow.Schema of its columns
    print(conn.adbc_get_table_types().read_all().to_pylist()) # [{'table_type': 'table'}, ...]
```

## What works today

The driver is a **skeleton** (issue #131). Supported:

- database/connection/statement lifecycle (`AdbcDatabase*`/`AdbcConnection*`/`AdbcStatement*` init, new,
  set options, release)
- `AdbcStatementSetSqlQuery` + `AdbcStatementExecuteQuery`: any row-returning statement, as an
  `ArrowArrayStream`; the query also sees the `.parquet` tables of the `uri` directory
- connection metadata (`GetInfo`, `GetObjects`, `GetTableSchema`, `GetTableTypes`), described above;
  each connection holds a session on the `uri` directory, and closing it frees it
- errors as `AdbcError` messages; ADBC API versions 1.0.0 and 1.1.0
- database options `uri`, `username`, `password` (the latter two accepted and ignored); connection
  options `adbc.connection.autocommit` and `adbc.connection.readonly`; autocommit is always on and
  `Commit`/`Rollback` are no-ops
- all scalar SQL types round-trip: booleans, all integer widths, floats, decimals, text, dates,
  timestamps (with and without time zone), intervals

Not yet (each returns `NOT_IMPLEMENTED`/`NOT_FOUND` rather than failing silently): parameter binding
(`StatementBind*`), bulk ingest, `GetStatistics`, `ReadPartition`, partitions, Substrait plans, cancel,
statement/connection `GetOption*`, and SQLSTATEs on errors. DDL and DML (`CREATE TABLE AS`,
`INSERT`, ...) need a session-backed statement; the connection's session exists (it serves the
metadata) but statements do not run on it yet.

## Testing the driver

```sh
just adbc-smoke        # builds the driver and runs a SELECT through AdbcDriverInit (ctypes) and,
                       # with adbc-driver-manager installed, through the real driver manager
uv run --no-sync --with adbc-driver-manager --with pyarrow python scripts/adbc_validation.py
                       # probes every feature area of the ADBC validation suite and prints a
                       # supported/gap table (the full suite is not vendored yet)
```
