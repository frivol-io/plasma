# plasma.adbc — the ADBC driver for Plasma

`plasma.adbc` builds `libplasma_adbc` (`.dylib`/`.so`), a self-contained ADBC driver: it links the
whole engine in through `plasma.capi` and exports `AdbcDriverInit`, the entry point an
[ADBC](https://arrow.apache.org/adbc/) driver manager looks up after loading the library. Any ADBC
client — dbt Fusion, `adbc_driver_manager` in Python, the Go/Java/.NET bindings — can then run SQL
against Plasma.

Status: **skeleton** (issue #131). Supported today:

- database/connection/statement init and release (`AdbcDatabase*`, `AdbcConnection*`, `AdbcStatement*`)
- `AdbcStatementSetSqlQuery` + `AdbcStatementExecuteQuery` for `SELECT`, run via `plasma_sql_open`;
  the query request carries the file tables of the connection's session, so it reads the `.parquet`
  tables of the database's `uri` directory
- `AdbcStatementExecuteUpdate` semantics (ExecuteQuery with `out = NULL`): DDL and DML on the
  connection's session — `CREATE TABLE AS`, `INSERT`, `COPY` — via `plasma_adbc_session_exec`, with
  `rows_affected`
- parameter binding: `AdbcStatementBind`/`AdbcStatementBindStream` with `$n` and `?` placeholders
  (rewritten into SQL literals by `plasma.capi.substitute_parameters`, one query run per bound row) and
  `AdbcStatementGetParameterSchema` (one nullable text field per parameter), via the
  `plasma_adbc_params_*` and `plasma_adbc_session_query` calls
- bulk ingest: the `adbc.ingest.target_table` / `adbc.ingest.mode` options (create/append/replace/
  create_append) with a bound batch or stream, via `plasma_adbc_session_ingest`; `NOT_FOUND` for
  append to a missing table, `ALREADY_EXISTS` for create over an existing one
- connection metadata over that session: `ConnectionGetInfo` (static driver info, built in C including
  the dense-union `info_value`), `ConnectionGetObjects` (the ADBC catalog hierarchy, with depth and
  pattern filters), `ConnectionGetTableSchema` (NOT_FOUND for a missing table) and `ConnectionGetTableTypes`,
  answered by the `plasma_meta_*` calls of `plasma.capi`
- `ConnectionGetStatistics` (row count always; null count, distinct count and min/max from a Parquet
  footer for file tables; empty with the full schema when no table matches) and
  `ConnectionGetStatisticNames`, answered by `plasma_meta_statistics` as flat rows that the driver nests
  into the ADBC statistics schema in C (the dense-union value column again, which the engine cannot build)
- options stored on the database/connection/statement, with all the `GetOption`/`GetOptionBytes`/
  `GetOptionInt`/`GetOptionDouble` and typed `SetOption*` callbacks; unknown keys answer `NOT_FOUND`
- cancel: `ConnectionCancel`/`StatementCancel` mark the connection's session cancelled
  (`plasma_session_cancel`); a statement fails with a `cancelled` error when it starts after the
  cancel, and a running result stream fails between its batches
- results as an `ArrowArrayStream` (Arrow C Stream Interface), one record batch per `get_next`
- errors as `AdbcError` messages with a SQLSTATE and vendor code (missing object `42P01`, syntax error
  `42601`, missing column `42703`, duplicate `42P07`, cancelled `57014`, internal `XX000`);
  ADBC API versions 1.0.0 and 1.1.0

Not yet: `ReadPartition`, partitions and Substrait (all answer `NOT_IMPLEMENTED` cleanly), and the
engine-level type gaps (TIME literals, bit strings, list literals). Autocommit is always
on; `ConnectionCommit`/`ConnectionRollback` are no-ops. Database options: `uri` is
the session's data directory (its `.parquet` files are the connection's tables), `username`/`password`
are stored and readable; connection options `adbc.connection.autocommit` and `adbc.connection.readonly`
must be `true`/`false` (defaults `true`/`false`); statement options are the `adbc.ingest.*` keys;
anything else returns `ADBC_STATUS_NOT_FOUND`.

## Build

```sh
just build-adbc
# or directly:
blood build plasma.adbc --emit cdylib -o build/libplasma_adbc.dylib   # .so on Linux
```

## Use

Point a driver manager at the library; the entry point defaults to `AdbcDriverInit`:

```python
from adbc_driver_manager import dbapi

with dbapi.connect(driver="build/libplasma_adbc.dylib") as conn:
    with conn.cursor() as cur:
        cur.execute("SELECT 1 + 1 AS two")
        print(cur.fetchall())            # [(2,)]
        cur.execute("SELECT ...")
        table = cur.fetch_record_batch().read_all()   # pyarrow.Table
```

## Smoke test

```sh
just adbc-smoke          # builds, then drives AdbcDriverInit through ctypes and reads the stream
# with the real driver manager as well:
uv run --no-sync --with adbc-driver-manager python scripts/adbc_smoke.py
```

## Validation-suite gaps

```sh
just adbc-validation     # probes every feature area of the ADBC validation suite and prints a
                         # supported/gap table (needs adbc-driver-manager + pyarrow via uv --with)
```

The full [adbc-drivers/validation](https://github.com/adbc-drivers/validation) suite is not vendored
yet; `scripts/adbc_validation.py` is the interim gap list (issue #131). The user-facing page is
[docs/user-guide/adbc.md](../../../docs/user-guide/adbc.md).

## Layout

- `package.blood` — package manifest; the `Ffi` block compiles `driver.c` and exports `AdbcDriverInit`.
- `lib.blood` — the `plasma_adbc_*` C ABI the driver shim calls: `AdbcDriverInit` (forwards to C), driver
  and engine versions, `plasma_adbc_open` (one SQL query via `plasma.capi.open_result`, with the
  connection's session handle for its file tables), `plasma_adbc_session_open` / `plasma_adbc_session_close`
  (the connection's session), `plasma_adbc_session_cancel` / `plasma_adbc_session_cancelled` (cancel),
  `plasma_adbc_meta_objects` / `plasma_adbc_meta_table_types` / `plasma_adbc_meta_table_schema` /
  `plasma_adbc_meta_statistics` (the metadata calls, including GetStatistics), `plasma_adbc_params_open` /
  `plasma_adbc_params_stream_open` / `plasma_adbc_params_push` / `plasma_adbc_params_close` (bound
  parameters), `plasma_adbc_session_query` / `plasma_adbc_session_exec` / `plasma_adbc_session_ingest`
  (session-backed statements with parameters, and bulk ingest), `plasma_adbc_params_schema`
  (GetParameterSchema), `plasma_adbc_result_schema` /
  `plasma_adbc_result_next` / `plasma_adbc_result_close`, and the `plasma_adbc_release_schema` /
  `plasma_adbc_release_array` callbacks that exported Arrow structs carry.
- `driver.c` — the ADBC driver itself: the `AdbcDriver` table, database/connection/statement state (with
  bound-parameter handles and a key-value option store per object), the `ArrowArrayStream` over an open
  result handle (which also polls the session's cancel flag between batches), a one-shot
  `ArrowArrayStream` over one exported batch (metadata, parameterized queries, empty ingest results),
  the static `GetInfo` and `GetStatisticNames` results built as Arrow C Data Interface structs, and the
  `GetStatistics` result nested in C from the engine's flat rows (the engine has no union arrays, so the
  driver makes the dense-union value column itself). Errors carry a SQLSTATE and a vendor code mapped
  from the ADBC status and the engine's message.
- `adbc.h` — vendored from
  [apache/arrow-adbc](https://github.com/apache/arrow-adbc), tag `apache-arrow-adbc-25`, commit
  `1f9f5540dbcb695c540dfcdafeea421c7d94adb1`, file `c/include/arrow-adbc/adbc.h` (Apache-2.0). To
  update, replace the file from that repo at the new pin and record the pin here.

Queries cross into C only as opaque `u64` handles, `[u8]` slices and out-params; all ADBC and Arrow
structs live in `driver.c`, and everything the engine does stays in Blood.
