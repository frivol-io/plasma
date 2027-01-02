# Interop

Arrays and record batches cross the C API as the
[Arrow C Data Interface](https://arrow.apache.org/docs/format/CDataInterface.html), so pyarrow,
pandas and other Arrow tools can read them. `pkg/bindings/capi/cdata.blood` implements it.

## Exporting

`export_array` and `export_batch` copy a Blood array into buffers allocated with `malloc`, then fill
an `ArrowArray` struct that the caller provides. `export_field` and `export_batch_schema` do the same
for `ArrowSchema`. A record batch becomes a struct array (format `+s`) with one child per column.
Arrays are always exported with offset 0, and the validity buffer is left out when there are no nulls.

The release callbacks are `plasma_arrow_release_array` and `plasma_arrow_release_schema`, exported by
`libplasma`. They free every buffer, child and string, then mark the struct released. Blood can't take
the address of its own functions, so the caller passes both addresses in.

## Importing

`import_array` and `import_batch` read an `ArrowArray` and `ArrowSchema` that another library filled,
honour their offsets (so sliced arrays work), and copy the data into Blood arrays. The caller keeps
ownership and calls the producer's release callbacks afterwards.

## Supported types

Booleans, signed and unsigned integers, floats, dates, times, timestamps (with or without a time
zone), durations, strings and binary in all three layouts (`u`/`z`, `U`/`Z` and the `vu`/`vz` views),
nested types at any depth (`+l`, `+L`, `+w:n`, `+s` and `+m`), Decimal128 (`d:p,s`, each value as
16 little-endian bytes), and record batches. Decimal256 raises an error that names the format, and
dictionary-encoded arrays raise an error asking to decode them.

A struct array without nulls at the top level is read as a record batch; one with nulls is read as a
`StructArray`. Exported lists keep their offsets and export the whole child array; imported lists are
rebased so the child holds only the values the lists use.

## Running a query

`plasma_sql` runs one SQL query and returns all its rows as one record batch. Its `request` is JSON:

```json
{
  "query": "SELECT * FROM places JOIN visits USING (id)",
  "files": [{"name": "visits", "path": "visits.parquet"}],
  "tables": ["places", "places"]
}
```

`files` are tables read from disk: a `.parquet` path goes to the Parquet reader, any other path is read
as CSV. `tables` names the table of each record batch passed in `schemas` and `arrays`, so a table in
memory may arrive as several batches with the same columns. The query runs on all cores, capped by
`PLASMA_MAX_THREADS`, and the result is written into `out_schema` and `out_array`, with its columns even
when there are no rows. An optional `"memory_limit"` in the request caps the bytes the query holds, as
`Settings.memory_limit` does; `PLASMA_MEMORY_LIMIT` overrides it, and when neither is set the budget defaults
to 80% of the machine's memory. The call returns 0, or the length of the message it wrote into `error` for a
syntax error, an unknown table, an unreadable file or a malformed request.

A request may also plan a dataframe into the query as a table, so the query and the frame optimize
and run together instead of the frame being collected first: `"frames": [{"name": "t", "source":
"frame_src", "ops": [...]}]` binds the frame's plan — the same `source` and `ops` a `plasma_frame`
request takes, see below — as a view of `name`. The binder substitutes the plan for the table, with
its columns renamed to `name` as `CREATE VIEW` stores them. The inputs the plan reads are the
request's own `files`, `delta`, `results` and `tables`, plus inline tables in `"blobs":
[{"name": "...", "format": "ndjson", "data": "..."}]`, under the names `source` and the join
operations name. The Python package sends a `LazyFrame` passed to `pm.sql` this way; a
`plasma_session_sql_open` request takes no `frames`, and the package collects a LazyFrame passed to
a connection instead.

## Plans as Substrait

A logical plan also crosses engine boundaries as a [Substrait](https://substrait.io) protobuf `Plan`:
`plasma.substrait.to_substrait` exports the supported subset (scan, filter, project, aggregate, sort,
limit, join and their expressions) and `from_substrait` imports it back. See [Substrait](substrait.md)
for the mapping and its limits.

## Dataframe queries and their plans

`plasma_frame` runs one dataframe query — `{"source": "orders", "ops": [...], "files": [...], "tables": [...]}`,
where a join names the other side the same way: `{"join": {"source": "lines", "ops": [...], "how": "left", "on": ["id"], "suffix": "_right"}}` —
and returns its rows as one record batch like `plasma_sql`; `plasma_frame_sink` writes them to the file its
request names in `sink` instead. `plasma_frame_explain` takes the same request plus
`{"explain": {"analyze": false, "format": "text"}}` and explains the frame instead of running it. It
returns the length of the explanation and writes min(length, `out_len`) of it into `out`, so a call with an
empty `out` only reports the length. The text is the same output as SQL `EXPLAIN` of the same query;
`"format": "json"` gives the same parts as a versioned JSON document, and `"analyze": true` also runs the
query and appends what the run produced (result rows, spilled bytes, what each Parquet scan read). It
returns 0, or the length of the message it wrote into `error`, when the query is refused.

## Results that stay in the engine

`plasma_sql_open` takes the same request and inputs as `plasma_sql`, and writes a handle into `handle` instead
of copying the rows out. The handle is a `std.hot` box that holds the result's batches, as the query made
them, until `plasma_result_close` frees it:

| Call | Does |
|---|---|
| `plasma_result_schema(handle, out_schema, ...)` | Exports the schema of the result |
| `plasma_result_rows(handle, &rows, ...)` | Writes the number of rows |
| `plasma_result_next(handle, out_array, ..., &more, ...)` | Moves the next batch out and exports it; `more` is false after the last one |
| `plasma_result_stream(handle, out_stream, ...)` | Fills an `ArrowArrayStream` that owns the result; its `release` callback closes it |
| `plasma_result_close(handle)` | Frees the result and removes the files of a sort it has not merged yet; closing twice does nothing |

A result without rows has one batch without rows. A request may also name results as tables:
`"results": [{"name": "totals", "handle": 7}]`. The engine copies their batches, so the result stays readable,
and it refuses a result that has handed out batches. A closed or unknown handle is an error that says so.

The Python `Result` holds a handle. `to_reader()` wraps `plasma_result_next` in a
`pyarrow.RecordBatchReader`, which also gives `__arrow_c_stream__`.

`DataFrame` and `LazyFrame` export the same way: the frame's one exported record batch is imported
into pyarrow (`Schema._import_from_c` / `RecordBatch._import_from_c`, which shares the engine's
buffers), wrapped in a one-batch `RecordBatchReader`, and handed out through the reader's
`__arrow_c_stream__`. `LazyFrame.__arrow_c_stream__` collects first; the one exception is passing a
`LazyFrame` to `pm.sql`, which plans it into the query as above. The Python package still builds
its streams with pyarrow instead of `plasma_result_stream`. `plasma_frame` also takes one batch per table name, unlike
`plasma_sql`, which groups several batches under one name, so `from_arrow` combines a multi-batch
table into one batch on the Python side.

`plasma_sql_open` runs every pipeline of the query but the last. When the last one streams (see
[results taken one batch at a time](execution.md#results-taken-one-batch-at-a-time)), each `plasma_result_next`
runs one more round of it, so a result larger than `memory_limit` can be read. `plasma_result_rows`
and passing the result as a table run the rest of the query first and keep its batches.

## Sessions and catalog metadata

`plasma_session_open` takes a JSON request `{"dir": ".plasma", "files": [{"name": "...", "path": "..."}], "memory_limit": 0}`
and writes a handle to a `Session` (see `pkg/bindings/capi/session.blood`) into `handle`; every `.parquet`
file directly in `dir` is registered as a table named after the file, like `CREATE TABLE AS` writes
them. `plasma_session_close` frees the handle. The metadata calls answer from the session:

| Call | Does |
|---|---|
| `plasma_meta_objects(request, out_schema, out_array, ...)` | Exports the ADBC `GetObjects` hierarchy of the session as one record batch: `{"session": 7, "depth": 0, "catalog": null, "db_schema": null, "table_name": null, "table_types": null, "column_name": null}`, where `depth` is 0 for all levels, 1 catalogs, 2 db schemas, 3 tables, and the rest are ADBC search patterns (`%`/`_`) |
| `plasma_meta_table_types(out_schema, out_array, ...)` | Exports the table types (`table`, `view`) as one batch with a `table_type` column |
| `plasma_meta_table_schema(request, out_schema, ...)` | Exports the schema of the table `{"session": 7, "catalog": null, "db_schema": null, "table": "orders"}` names; a missing table fails with a message starting `not found:` |
| `plasma_meta_statistics(request, out_schema, out_array, ...)` | Exports the flat statistics rows of `{"session": 7, "catalog": null, "db_schema": null, "table": null}` (patterns as above) as one batch: row count per table, plus per-column null count, distinct count and min/max from a Parquet footer when the table is a file. Flat because `plasma.columnar` has no union arrays, so the ADBC driver nests the rows into the statistics schema's dense-union value column in C |
| `plasma_session_cancel(handle, ...)` | Marks the session cancelled if a statement is running on it; `plasma_session_cancelled(handle)` reports (and clears) a pending cancel |

The plain functions `open_session`, `close_session`, `box_session`, `with_session`, `session_files`,
`objects_batch`, `table_schema_of`, `statistics_rows`, `statistics_batch`, `export_objects`,
`export_table_schema`, `export_statistics`, `table_types_batch`, `session_cancel` and `session_cancelled`
are what packages that wrap the C API (such as the ADBC driver) call directly. `session_files` gives the
session's file tables as the `files` of a query request, so a query sees the same tables the metadata
lists.

A session handle points at a small slot box holding the session's own box plus two atomics (running,
cancelled). A statement takes the session box for its whole run, but the slot box is only borrowed
briefly, so `plasma_session_cancel` can set the flag mid-run: the next statement start fails with a
`cancelled` error, and the ADBC driver's result stream polls the flag between batches. Cancelling an
idle session is a no-op.

## Statements with bound parameters and ingest

Plasma's SQL has `$n` placeholders (and the ADBC driver also accepts `?`, numbered in order), but the engine
binds no parameter values itself, so the C API rewrites parameters into SQL literals: `substitute_parameters`
walks the lexer's tokens of a query — so string literals, quoted identifiers, comments and dollar-quoted
strings are never touched — and replaces each `$n`/`?` with `Literal.to_sql` of the bound value, which keeps
the value's type (a null becomes `CAST(NULL AS ...)`). A bound record batch (one column per parameter)
becomes `params.blood`'s `Params` behind a handle:

| Call | Does |
|---|---|
| `plasma_params_open(schema, array, &handle, ...)` | Imports one record batch and keeps it as the bound parameters |
| `plasma_params_stream_open(schema, &handle, ...)` | Opens an empty bound stream with the stream's schema |
| `plasma_params_push(handle, schema, array, ...)` | Imports one more batch of the bound stream |
| `plasma_params_close(handle)` | Frees the parameter set; closing twice does nothing |
| `plasma_session_query(request, out_schema, out_array, ...)` | Runs a query on a session and exports its rows as one batch: `{"session": 7, "sql": "SELECT ... WHERE x = $1", "bind": 0, "stream": 0}`; a bound batch runs the query once per bound row, so `SELECT $1` with 3 bound rows answers 3 rows |
| `plasma_session_sql_open(request, schemas, arrays, &handle, ...)` | Runs any statement and writes a result handle like `plasma_sql_open`: `{"session": 7, "query": "...", "files": [], "tables": [], "results": [], "progress": 0}`. The tables in the request exist for that statement only. A query's rows are made as they are taken, from the files of its tables, so call `plasma_result_rows` to keep them before a statement that changes those tables. `pm.Connection` uses this function |
| `plasma_session_exec(request, &rows, ...)` | Runs any statement on a session (same request) and writes the rows it affected; a bound stream drives an `INSERT INTO ... VALUES (?, ...)` whole, appending all its rows at once |
| `plasma_session_ingest(request, &rows, ...)` | Ingests the bound data into a table: `{"session": 7, "table": "orders", "db_schema": null, "mode": "create", "bind": 0, "stream": 0}`, where `mode` is `create` (write `<dir>/<table>.parquet` like `CREATE TABLE AS`), `append`, `replace` or `create_append`; a missing table fails with `not found:`, an existing one with `create` with `already exists` |
| `plasma_params_schema(request, out_schema, ...)` | Exports the parameter schema of `{"sql": "SELECT $1, $2"}`: one nullable text field per parameter, named `param1`, ... |

`Session.ingest` (see `pkg/bindings/capi/session.blood`) is the engine side of the ingest: `create`/`replace`
write the Parquet file and register the table like `CREATE TABLE AS` (a bound stream with no batches still
creates the empty table with its schema), `append` scans the bound batches under a fresh source and appends
them to the existing table like `INSERT` does. The plain functions `open_params`, `open_params_stream`,
`push_params`, `close_params`, `run_session_query`, `run_session_exec`, `run_session_ingest`,
`params_schema`, `parameter_count`, `substitute_parameters` and `literals_of_batch` are what wrappers call
directly. A query without placeholders runs once whatever is bound; a query with placeholders and fewer
bound columns fails with a parameter-count mismatch.

## ADBC driver

`pkg/bindings/adbc` builds `libplasma_adbc`, an [ADBC](https://arrow.apache.org/adbc/) driver that
links the engine in through `plasma.capi` and exports `AdbcDriverInit`, the entry point the ADBC
driver manager calls after loading the library. `driver.c` implements the `AdbcDriver` table and the
`AdbcDatabase`/`AdbcConnection`/`AdbcStatement` state; `lib.blood` exports the `plasma_adbc_*` functions
it calls, which wrap the plain functions of `plasma.capi` (`open_result`, `export_result_schema`,
`export_result_next`, `close_result`). A C source can only reference the root package's own exports —
a cdylib links just those — so the shim never calls `plasma_*` directly.

`AdbcStatementExecuteQuery` runs the query with `plasma_sql_open` and wraps the result handle in an
`ArrowArrayStream`: `get_schema` exports the schema, each `get_next` moves out the next batch with
`plasma_result_next` (a released, i.e. `NULL`, array marks the end), `release` closes the handle. The
exported structs carry this driver's own `plasma_adbc_release_schema`/`plasma_adbc_release_array`
callbacks, which call `plasma.capi.release_schema_at`/`release_array_at`. The `blood_*` runtime symbols
are resolved with `dlsym` on the library's own handle, so the same file links into test binaries.

`AdbcConnectionInit` opens a session on the database's `uri` directory (`plasma_session_open`), so the
connection's metadata calls and queries share its tables; the file tables go into every query request
(`plasma_adbc_open` takes the session handle). The metadata calls answer over it: `ConnectionGetObjects`
and `ConnectionGetTableTypes` export one batch with `plasma_meta_objects`/`plasma_meta_table_types` and
serve it from a one-shot `ArrowArrayStream`; `ConnectionGetTableSchema` exports the schema directly with
`plasma_meta_table_schema` and maps the `not found:` error to `ADBC_STATUS_NOT_FOUND`; `ConnectionGetInfo`
builds the static driver info in C — including the dense-union `info_value` of the ADBC INFO_SCHEMA, which
the engine cannot express because `plasma.columnar` has no union type — and serves that from a one-shot
stream too.

`AdbcStatementExecuteQuery` dispatches on the statement's state: with an `adbc.ingest.target_table` option
set and no SQL query it bulk-ingests the bound data (`plasma_adbc_session_ingest`, with the
`adbc.ingest.mode` option; `rows_affected` is the rows written); with bound parameters
(`StatementBind`/`StatementBindStream`, kept as `plasma_adbc_params_*` handles — the driver copies the
caller's batch/stream and releases the caller's structs itself) it runs the query on the session with
`plasma_adbc_session_query` and serves the one batch from a one-shot stream; with no bound data and an
`out` stream it runs the query streaming as before (`plasma_adbc_open`); with no `out` (what
`AdbcStatementExecuteUpdate` does) it runs any statement on the session with `plasma_adbc_session_exec`
and reports the rows affected — so `CREATE TABLE AS`/`INSERT` work through it.
`StatementGetParameterSchema` answers with `plasma_adbc_params_schema`. `ConnectionGetStatistics` calls
`plasma_adbc_meta_statistics` (flat rows) and nests them into the ADBC statistics schema in C —
including the dense-union `statistic_value` — serving the result from a one-shot stream, empty with the
full schema when no table matches; `ConnectionGetStatisticNames` is static in C. `ConnectionCancel` and
`StatementCancel` call `plasma_adbc_session_cancel` on the connection's session, and the result stream's
`get_next` polls `plasma_adbc_session_cancelled` between batches. Options live in a small key-value
store per database/connection/statement in C, read by all the `GetOption*` callbacks and written by the
`SetOption*` ones (unknown keys answer `NOT_FOUND`). `ReadPartition`, `StatementExecutePartitions` and
`StatementSetSubstraitPlan` answer `NOT_IMPLEMENTED` with a message. Engine wordings map to statuses
and SQLSTATEs in `plasma_adbc_query_error`/`plasma_adbc_sqlstate_of`: `not found:` or `does not exist`
to `NOT_FOUND`/`42P01`, `already exists` to `ALREADY_EXISTS`/`42P07`, `cancelled` to
`CANCELLED`/`57014`, `syntax error:` to `42601`, a missing column to `42703`, and the status's class
otherwise (`0A000`, `22023`, `XX000`, ...); the vendor code says engine (1) or Blood trap (2).
`scripts/adbc_smoke.py` builds the driver and runs a SELECT, bind and
ingest through ctypes, and through `adbc_driver_manager` when that package is installed;
`scripts/adbc_validation.py` probes every feature area of the ADBC validation suite and prints the
supported/gap table. The official suite itself (adbc-drivers/validation, pinned in the `justfile`)
runs in CI against the built driver: `tests/adbc/` holds the driver quirks and pytest wiring, and
`scripts/adbc_validation_suite.py` checks every suite test against `tests/adbc/expectations.list`,
so regressions fail and newly-passing tests get noticed (pytest coverage in
`python/tests/test_adbc.py`; the user-facing page is
[user-guide/adbc.md](../user-guide/adbc.md)).

## Progress

To follow a query from another thread:

1. Call `plasma_progress_open` for a handle.
2. Add it to the request as `"progress": handle`. `plasma_sql`, `plasma_sql_open`, `plasma_session_sql_open`,
   `plasma_frame` and `plasma_frame_sink` take it.
3. While the query runs, call `plasma_progress_read` from the other thread, for example ten times per second.
4. Call `plasma_progress_close`.

Use one handle for one query. `plasma_progress_read` gives these numbers, all 0 before the query runs:

| Number | Meaning |
|---|---|
| `pipelines` | How many pipelines the plan has |
| `finished` | How many are done |
| `rows` | The rows of all tables the query scans, counted once for each scan |
| `rows_done` | How many of those are done |

It returns `false` and writes nothing if the handle is closed or a worker is writing to it. Keep the last numbers
then, and try again later.

## ABI version

`plasma_abi_version()` returns the version of the C API. The Python package refuses to load a
`libplasma` whose version differs from its own `ABI_VERSION`. `pkg/bindings/capi/abi/v<N>.h` holds
the `plasma_` declarations of version N, and the `capi` check fails when the generated `plasma.h`
no longer matches them. Changing an exported function means bumping the version in
`pkg/bindings/capi/lib.blood` and `python/plasma/_native.py` and adding the next `v<N>.h`.

## Errors and threads

A Blood trap inside a C API call doesn't crash the host. The call returns zero, and
`blood_last_trap_code()` and `blood_last_trap_msg()` describe the trap on the same thread until its
next call. `plasma._native.call` checks the code after every call and raises `EngineError`, with the
code in `EngineError.code` and the trap message in the text. A zero return is not enough to tell
success from a trap: `plasma_arrow_roundtrip` returns zero on success too.

A thread that Blood didn't start calls `blood_thread_enter()` before its first call, so its Blood
memory is freed when the thread exits. `plasma._native.call` does this once per Python thread.
ctypes releases the GIL during every call, so Python threads can run engine calls at the same time.

## Limits

Export shares buffers: the data buffers written into an `ArrowArray` are the addresses of plasma's
own memory, and the array (or batch) that owns them sits in a `std.hot` box whose handle is in the
struct's `private_data`, so the release callback frees it — the consumer reads the same memory
plasma holds instead of a copy. Only what has no plasma counterpart is materialized, such as the
sizes buffer of a view array. Import still copies, because Blood can't yet view foreign memory as a
slice ([#179](https://github.com/frivol-io/plasma/issues/179), anomalyco/blood#9104). State that
lives across calls, such as an open result, also sits in a `std.hot` box behind a `u64` handle. The
C API has no `ArrowArrayStream` of its own: the Python package builds one with pyarrow from
`plasma_result_next`, and the ADBC driver builds one in `pkg/bindings/adbc/driver.c` (above).

`plasma_arrow_roundtrip` imports a value and exports it again. The pytest suite uses it to check
every type against pyarrow, and to check that repeated round trips don't leak.
