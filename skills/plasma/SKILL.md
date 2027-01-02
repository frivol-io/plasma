---
name: plasma
description: Use Plasma, the Blood-based dataframe and SQL engine, from Python (`import plasma as pm`). Use when a task runs SQL or dataframe queries over CSV, Parquet or Delta Lake data from Python, writes results to CSV or Parquet, or inspects a query plan with explain().
---

# Plasma

Plasma is a dataframe and SQL engine written in Blood, with a Python API: `pip install blood-plasma`,
then `import plasma as pm`. It is **pre-alpha**: nothing is stable yet. SQL and the dataframe API
compile to one logical plan and one executor that runs on all cores and streams data larger than
memory.

Every `python` code block in this skill is extracted and run in CI, so anything shown as available
really works. The `skill-examples` prek hook (pre-push stage, so also in CI) runs each block with
`uv run --no-sync python` in a fresh temporary directory that contains a small `fixture.csv`;
run it locally with `prek run skill-examples --all-files --stage pre-push`. Keep new examples
self-contained: import what the block uses, and create any files it needs in a temporary directory.

## Status (M1)

| Feature | Status |
|---|---|
| `import plasma`, `plasma.__version__` | available |
| SQL from Python: `pm.sql(...)` returns a `Result` (`to_arrow()`, `to_pandas()`, `to_reader()`, `num_rows`, `columns`) | available |
| DataFrame API: `pm.DataFrame({...})`, `LazyFrame` (`select`, `filter`, `sort`, `limit`, `head`, `group_by(...).agg(...)`), expressions (`pm.col`, `pm.lit`, `pm.sum`/`min`/`max`/`avg`/`count`), `collect()` | available |
| File scans: `pm.scan_csv`, `pm.scan_parquet`, `pm.scan_delta`, and eager `pm.read_csv`, `pm.read_parquet`, `pm.read_delta` | available |
| File writes: `pm.write_csv`, `pm.write_parquet`, `LazyFrame.sink_csv`, `LazyFrame.sink_parquet` | available |
| Interop: `pm.from_arrow`, `pm.from_pandas` in; `DataFrame.to_arrow()` (a `pyarrow.Table`), `to_pandas()`, `to_pylist()` out | available |
| `LazyFrame.explain(analyze=..., format="text" \| "json")` | available |
| `LazyFrame.plan(analyze=...)`: drawn in a notebook; `Plan.write_trace(path)` for Perfetto | available |
| `with pm.progress():` shows a progress bar for queries over half a second | available |
| Delta Lake reads: `scan_delta`/`read_delta`/`pm.DeltaTable` with `version=`/`at=`, deletion vectors, column mapping, file skipping | available |
| SQL `INTERVAL` literals and date/timestamp arithmetic | available |
| `pm.connect(dir).sql(...)`: `CREATE TABLE AS`, `CREATE VIEW`, `CREATE SCHEMA`, `DROP` of each, `ALTER ... RENAME TO`, `INSERT`, `COPY`, `EXPLAIN` | available; `pm.sql` refuses them (see below) |
| `information_schema.schemata`, `tables`, `views`, `columns` on a connection | available |
| Delta Lake writes and `DELETE`/`UPDATE`/`MERGE` | Blood API only (`plasma.formats.delta` `TableWriter`/`DmlWriter`); not exposed from Python yet |
| `EXPLAIN` inside `pm.sql` | refused (a plan has no rows); use `LazyFrame.explain()` |
| Object storage (S3, GCS, Azure) | planned (M5), not for production |

## SQL from Python: `pm.sql`

`pm.sql` runs one SQL statement on all cores and returns its rows as a `Result`. Tables are named in
the query and found among the keyword arguments of the call, then the local and global variables of
the caller. A table is a `pyarrow.Table`/`RecordBatch`, a `pandas.DataFrame`, a previous `Result`,
any object with `__arrow_c_stream__`, or a file path (`.parquet` is read as Parquet, another path as
CSV, a Delta table folder as Delta).

```python
import pyarrow as pa
import plasma as pm

orders = pa.table({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
r = pm.sql("SELECT city, sum(qty) AS total FROM orders GROUP BY city ORDER BY city")
print(r)                            # <plasma.Result: 2 rows, columns city, total>
print(r.num_rows, r.columns)       # 2 ['city', 'total']
print(r.to_arrow().to_pydict())     # {'city': ['Lima', 'Oslo'], 'total': [5, 5]}; a pyarrow.Table
print(pm.sql("SELECT city FROM totals WHERE total > 4", totals=r).to_arrow().to_pydict())
# {'city': ['Lima', 'Oslo']}  -- a Result is a table for the next query
```

```python
import os
import tempfile

import pyarrow as pa
import pyarrow.parquet as pq
import plasma as pm

with tempfile.TemporaryDirectory() as d:
    sales = os.path.join(d, "sales.parquet")
    pq.write_table(pa.table({"item": ["a", "b", "a"], "qty": [2, 5, 3]}), sales)
    items = os.path.join(d, "items.csv")
    with open(items, "w") as f:
        f.write("item,label\na,Apple\nb,Banana\n")
    out = pm.sql(
        "SELECT label, sum(qty) AS total FROM sales JOIN items USING (item) GROUP BY label ORDER BY label",
        sales=sales,   # a path: .parquet reads as Parquet
        items=items,  # any other path reads as CSV
    )
    print(out.to_arrow().to_pydict())  # {'label': ['Apple', 'Banana'], 'total': [5, 5]}
```

A `Result` holds the rows in the engine, in the batches the query made. `to_arrow()` keeps them
(and needs pyarrow), while `to_reader()` hands out one batch at a time and the rows are gone after;
passing the result to another `pm.sql` call uses it as a table without going through pyarrow.

## DataFrames: `DataFrame` and `LazyFrame`

A `LazyFrame` is lazy: `select`, `filter`, `sort`, `limit` and `group_by` build a plan and nothing
runs until `collect()`, which returns an eager `DataFrame` holding the rows in the engine.
`DataFrame.to_arrow()` gives a `pyarrow.Table` (and `to_pandas()` a `pandas.DataFrame`); Arrow and
pandas are interop edges, so build frames with `pm.DataFrame({...})` or `pm.from_arrow(table)`.

```python
import plasma as pm

orders = pm.DataFrame({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
lf = (
    orders.lazy()
    .filter(pm.col("qty") > 2)
    .select(pm.col("city"), (pm.col("qty") * 2).alias("double"))
    .sort(pm.col("double").desc())
)
df = lf.collect()                    # a DataFrame
print(type(df).__name__, df.shape, df.columns)   # DataFrame (2, 2) ['city', 'double']
print(df.to_pylist())               # [{'city': 'Lima', 'double': 10}, {'city': 'Oslo', 'double': 6}]

print(
    orders.lazy()
    .group_by(pm.col("city"))
    .agg(pm.sum(pm.col("qty")).alias("total"), pm.count().alias("n"))
    .sort(pm.col("city"))
    .collect()
    .to_pylist()
)
# [{'city': 'Lima', 'total': 5, 'n': 1}, {'city': 'Oslo', 'total': 5, 'n': 2}]
```

Expressions combine with `+ - * / %`, the comparisons `= <> < <= > >=`, and `& | ~` for and/or/not.
`expr.alias("name")` names a result column, `expr.cast("text")` casts like `CAST(expr AS text)`,
`expr.desc()` sorts descending, and `limit(count, offset)` keeps at most `count` rows after
skipping `offset`.

## Reading and writing CSV and Parquet

`pm.scan_csv(path)`/`pm.scan_parquet(path)` return a lazy frame over a file; `pm.read_csv(path)`/
`pm.read_parquet(path)` read it into a `DataFrame` right away. Write with `pm.write_csv(data, path)`
and `pm.write_parquet(data, path)` — `data` may be a `DataFrame`, a `LazyFrame`, a dict of columns,
or a pyarrow/pandas table — or with `lf.sink_csv(path)`/`lf.sink_parquet(path)` on a lazy frame.

```python
import os
import tempfile

import pyarrow as pa
import pyarrow.parquet as pq
import plasma as pm

with tempfile.TemporaryDirectory() as d:
    csv = os.path.join(d, "orders.csv")
    with open(csv, "w") as f:
        f.write("city,qty\nOslo,2\nLima,5\nOslo,3\n")
    print(pm.scan_csv(csv).filter(pm.col("qty") > 2).collect().to_pylist())
    # [{'city': 'Lima', 'qty': 5}, {'city': 'Oslo', 'qty': 3}]
    print(pm.read_csv(csv).to_pylist())
    # [{'city': 'Oslo', 'qty': 2}, {'city': 'Lima', 'qty': 5}, {'city': 'Oslo', 'qty': 3}]

    parquet = os.path.join(d, "orders.parquet")
    pq.write_table(pa.table({"city": ["Oslo", "Lima"], "qty": [2, 5]}), parquet)
    lf = pm.scan_parquet(parquet).group_by(pm.col("city")).agg(pm.sum(pm.col("qty")).alias("total"))
    table = lf.sort(pm.col("city")).collect().to_arrow()
    print(type(table).__name__, table.to_pydict())   # Table {'city': ['Lima', 'Oslo'], 'total': [5, 2]}

    out = os.path.join(d, "out.parquet")
    pm.write_parquet(lf.sort(pm.col("city")), out)
    print(pm.read_parquet(out).to_pylist())
    # [{'city': 'Lima', 'total': 5}, {'city': 'Oslo', 'total': 2}]
```

## Inspecting a query: `LazyFrame.explain`

`lf.explain()` prints the logical, optimized and physical plans of a lazy frame — the same text as
SQL `EXPLAIN` of the same query — without running it, and does not use the frame up.
`explain(analyze=True)` also runs the frame and appends an `Execution` part with the result rows and
the bytes spilled to disk, and an `Operators` part with the rows, time and memory of each step.
`format="json"` returns the same parts as a versioned JSON document.

```python
import json

import plasma as pm

lf = pm.DataFrame({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]}).lazy().filter(pm.col("qty") > 2)
print(lf.explain())
# Logical plan
#   Filter t.qty > CAST(2 AS bigint)
#     Scan frame_src (city, qty)
# ... optimized and physical plans ...
print(lf.explain(analyze=True).split("Execution")[-1].strip())
# Result rows: 2
#   Spilled bytes: 0
doc = json.loads(lf.explain(format="json"))
print(doc["version"], [p["title"] for p in doc["parts"]])
# 2 ['Logical plan', 'Optimized plan', 'Physical plan']
print(lf.collect().to_pylist())   # [{'city': 'Lima', 'qty': 5}, {'city': 'Oslo', 'qty': 3}]
```

In a notebook, end a cell with `lf.plan(analyze=True)` to draw the steps with their rows and time.
`lf.plan(analyze=True).write_trace("trace.json")` saves them for https://ui.perfetto.dev.

## Delta Lake tables

A Delta table is the folder with the `_delta_log` in it. `pm.scan_delta(path)` is a lazy frame over
it, `pm.read_delta(path)` reads it right away, and both take `version=` (a commit number) or `at=` (a
`datetime` or RFC 3339 string) to read an older snapshot. In `pm.sql`, pass the folder path or a
`pm.DeltaTable(path, version=..., at=...)`. The scan applies deletion vectors and column mapping
and skips files the log's partition values and statistics rule out. The example below writes the
two-commit log by hand, because Python has no Delta write API yet (see the status table).

```python
import json
import os
import tempfile

import pyarrow as pa
import pyarrow.parquet as pq
import plasma as pm

with tempfile.TemporaryDirectory() as d:
    table = os.path.join(d, "events")
    os.makedirs(os.path.join(table, "_delta_log"))
    pq.write_table(pa.table({"id": [1, 2], "city": ["Oslo", "Lima"]}), os.path.join(table, "part-0.parquet"))
    pq.write_table(pa.table({"id": [3], "city": ["Rome"]}), os.path.join(table, "part-1.parquet"))
    schema = {"type": "struct", "fields": [
        {"name": "id", "type": "long", "nullable": False},
        {"name": "city", "type": "string", "nullable": True},
    ]}
    log0 = os.path.join(table, "_delta_log", "00000000000000000000.json")
    log1 = os.path.join(table, "_delta_log", "00000000000000000001.json")
    with open(log0, "w") as f:
        f.write(json.dumps({"protocol": {"minReaderVersion": 1, "minWriterVersion": 2}}) + "\n")
        f.write(json.dumps({"metaData": {"id": "t", "format": {"provider": "parquet", "options": {}},
                                          "schemaString": json.dumps(schema), "partitionColumns": [],
                                          "configuration": {}, "createdTime": 0}}) + "\n")
        f.write(json.dumps({"add": {"path": "part-0.parquet", "partitionValues": {},
                                     "size": os.path.getsize(os.path.join(table, "part-0.parquet")),
                                     "modificationTime": 0, "dataChange": True}}) + "\n")
    with open(log1, "w") as f:
        f.write(json.dumps({"add": {"path": "part-1.parquet", "partitionValues": {},
                                    "size": os.path.getsize(os.path.join(table, "part-1.parquet")),
                                    "modificationTime": 0, "dataChange": True}}) + "\n")
    # Without in-commit timestamps, a commit's time is its log file's time.
    os.utime(log0, (1.0, 1.0))
    os.utime(log1, (2.0, 2.0))

    print(pm.scan_delta(table).filter(pm.col("id") > 1).collect().to_pylist())
    # [{'id': 2, 'city': 'Lima'}, {'id': 3, 'city': 'Rome'}]
    print(pm.read_delta(table, version=0).to_pylist())
    # [{'id': 1, 'city': 'Oslo'}, {'id': 2, 'city': 'Lima'}]
    print(pm.read_delta(table, at="1970-01-01T00:00:01.500Z").to_pylist())
    # [{'id': 1, 'city': 'Oslo'}, {'id': 2, 'city': 'Lima'}]
    print(pm.sql("SELECT city FROM events WHERE id = 3", events=pm.DeltaTable(table)).to_arrow().to_pydict())
    # {'city': ['Rome']}
    print(pm.sql("SELECT count(*) AS n FROM events", events=pm.DeltaTable(table, version=0)).to_arrow().to_pydict())
    # {'n': [2]}
```

## Statements `pm.sql` refuses

`pm.sql` runs one query per call and keeps nothing. Statements that make or change tables and views need a
connection to a data directory. Each table is a Parquet file there; views are saved too. Pass your
own tables as keyword arguments: unlike `pm.sql`, a connection does not look at your variables.

```python
import tempfile

import plasma as pm
import pyarrow as pa

orders = pa.table({"city": ["Oslo", "Lima"], "qty": [2, 5]})
with tempfile.TemporaryDirectory() as tmp, pm.connect(tmp) as con:
    made = con.sql("CREATE TABLE big AS SELECT * FROM o WHERE qty > 2", o=orders)
    print(made.to_arrow().column("rows").to_pylist())
    # [1]
    print(con.sql("SELECT city FROM big").to_arrow().to_pydict())
    # {'city': ['Lima']}
```

`UPDATE`, `DELETE` and other DML are syntax errors that name what is supported. A second statement in one
call is an error too.

```python
import plasma as pm

for stmt in [
    "CREATE VIEW v AS SELECT 1 AS x",
    "DROP VIEW v",
    "CREATE TABLE t AS SELECT 1 AS x",
    "DELETE FROM t",
    "EXPLAIN SELECT 1",
    "SELECT 1; SELECT 2",
]:
    try:
        pm.sql(stmt)
    except pm.SqlError as e:
        print(f"{stmt!r} -> {e}")
# 'CREATE VIEW v AS SELECT 1 AS x' -> syntax error: CREATE VIEW stores a query under a name and
#   returns no rows; run it as a statement on a session, not as a query
# 'DROP VIEW v' -> syntax error: DROP VIEW removes a stored query and returns no rows; ...
# 'CREATE TABLE t AS SELECT 1 AS x' -> syntax error: CREATE TABLE AS writes a file and returns no
#   rows; run it as a statement on a session, not as a query
# 'DELETE FROM t' -> syntax error: expected SELECT, but found `DELETE`; only queries, EXPLAIN,
#   INSERT, COPY, ALTER ... RENAME, and CREATE and DROP of tables, views and schemas are supported so far
# 'EXPLAIN SELECT 1' -> syntax error: EXPLAIN shows the plans of a query and has no result to use
#   here; leave it out
# 'SELECT 1; SELECT 2' -> syntax error: found a second statement; run one statement at a time
```

## INTERVAL literals

SQL `INTERVAL` literals work in `pm.sql`: `INTERVAL '1 day'`, `INTERVAL '1' DAY`, arithmetic with
dates and timestamps, and casts to `text`.

```python
import plasma as pm

print(pm.sql("""
    SELECT CAST(TIMESTAMP '2024-01-31 12:00:00' + INTERVAL '1 day' AS text) AS moved,
           CAST(INTERVAL '1 day 02:03:04.5' AS text) AS printed,
           CAST(TIMESTAMP '2024-01-02 00:00:00' - TIMESTAMP '2024-01-01 00:00:00' = INTERVAL '1' DAY AS text) AS one_day
""").to_arrow().to_pydict())
# {'moved': ['2024-02-01 12:00:00'], 'printed': ['1 day 02:03:04.5'], 'one_day': ['true']}
```

## Common mistakes and how to read errors

Errors are `pm.SqlError` (a `ValueError`); the message says what went wrong and what to do about
it.

```python
import pyarrow as pa
import plasma as pm

# A table name that is found nowhere says where Plasma looked:
try:
    pm.sql("SELECT * FROM shipments")
except pm.SqlError as e:
    print(e)
# table shipments does not exist, ... Plasma looked for `shipments` in the keyword arguments of
# pm.sql, then in the caller's local and global variables; pass it as a keyword argument or name a
# variable after it

# Names in SQL are lower case unless quoted, so a variable with capitals needs double quotes:
Orders = pa.table({"qty": [3]})
print(pm.sql('SELECT qty FROM "Orders"').to_arrow().to_pydict())   # {'qty': [3]}

# Double quotes are identifiers, single quotes are text; a missing column names the ones there are:
try:
    pm.DataFrame({"a": [1]}).lazy().select(pm.col("nope")).collect()
except pm.SqlError as e:
    print(e)   # column nope does not exist; the columns here are a

# to_arrow()/to_pandas() take a DataFrame's rows out; run the query again instead of reusing it:
df = pm.DataFrame({"a": [1, 2]})
_ = df.to_arrow()
try:
    df.to_pylist()
except pm.SqlError as e:
    print(e)   # this DataFrame's rows were already taken by to_arrow() or to_pandas(); ...

# The batches of a Result can be taken once; call to_arrow() first to keep the rows:
r = pm.sql("SELECT 1 AS one")
_ = list(r.to_reader())
try:
    r.to_arrow()
except pm.SqlError as e:
    print(e)   # the rows of this result have been read already; call to_arrow() first to keep them
```

## Tuning

Every query runs on all CPU cores by default; set `PLASMA_MAX_THREADS=4` before starting Python
to cap the worker threads, and `PLASMA_MEMORY_LIMIT=8GB` to set the memory limit a query runs
under (queries that need more spill to disk instead of failing, with the same answer). Both are
read when a query starts.

Docs: https://frivol-io.github.io/plasma/ — see the user guide pages
[SQL from Python](https://frivol-io.github.io/plasma/user-guide/sql-from-python.html) and
[Dataframes](https://frivol-io.github.io/plasma/user-guide/dataframes.html); this skill mirrors them.
