# Reading data: scans

`pm.scan_csv`, `pm.scan_parquet` and `pm.scan_delta` return a lazy frame over a file or table
folder: nothing is read until `collect()` runs the plan (or a sink writes it). The eager twins
`pm.read_csv`, `pm.read_parquet` and `pm.read_delta` read the whole input into a `DataFrame` right
away. All examples below create their fixtures under `/tmp`.

## CSV

`pm.scan_csv(path)` reads a CSV file with a header row: the header names the columns and the types
are inferred from the first rows. The file is parsed in chunks of about 1 MiB on all cores, so a
file larger than memory is fine.

```{doctest}
>>> import os, tempfile
>>> import plasma as pm
>>> with tempfile.TemporaryDirectory(dir="/tmp") as d:
...     csv = os.path.join(d, "orders.csv")
...     with open(csv, "w") as f:
...         _ = f.write("city,qty\nOslo,2\nLima,5\nOslo,3\n")
...     print(pm.scan_csv(csv).filter(pm.col("qty") > 2).collect().to_pylist())
...     print(pm.read_csv(csv).to_pylist())
[{'city': 'Lima', 'qty': 5}, {'city': 'Oslo', 'qty': 3}]
[{'city': 'Oslo', 'qty': 2}, {'city': 'Lima', 'qty': 5}, {'city': 'Oslo', 'qty': 3}]
```

A CSV file follows RFC 4180; input that breaks its quoting or row rules fails the query that reads
it. See [CSV](../formats/csv.md).

## Parquet

`pm.scan_parquet(path)` reads a Parquet file lazily: only the columns the query uses, and — with a
`WHERE` on a column the file is sorted by — only the row groups that can match, from the statistics
in the footer. `explain(analyze=True)` shows what a scan read and skipped:

```{doctest}
>>> import pyarrow as pa
>>> import pyarrow.parquet as pq
>>> with tempfile.TemporaryDirectory(dir="/tmp") as d:
...     parquet = os.path.join(d, "orders.parquet")
...     _ = pq.write_table(pa.table({"city": ["Oslo", "Lima"], "qty": [2, 5]}), parquet)
...     lf = pm.scan_parquet(parquet).filter(pm.col("qty") > 2)
...     print(lf.collect().to_pylist())
...     print(lf.explain(analyze=True).split("Execution")[1].strip())
[{'city': 'Lima', 'qty': 5}]
Result rows: 1
  Spilled bytes: 0
  Scan pipeline 1: values read 3, pages read 2, pages skipped 0, row groups read 1, skipped by statistics 0, by bloom filter 0, by page index 0
```

See [How Plasma optimizes queries](optimizing.md#data-in-parquet-files-is-skipped) and
[Parquet](../formats/parquet.md).

## Delta Lake

A Delta table is the folder with the `_delta_log` in it. `pm.scan_delta(path)` is a lazy frame over
its newest version; `pm.read_delta(path)` reads it right away. Both take `version=` (a commit
number) or `at=` (a `datetime` or an RFC 3339 string) to read an older snapshot. The scan applies
deletion vectors and column mapping of the log and skips the files that its partition values and
statistics rule out.

The example writes the two-commit log by hand, because Python has no Delta write API yet:

```{doctest}
>>> import json
>>> d = tempfile.mkdtemp(dir="/tmp")
>>> table = os.path.join(d, "events")
>>> os.makedirs(os.path.join(table, "_delta_log"))
>>> _ = pq.write_table(pa.table({"id": [1, 2], "city": ["Oslo", "Lima"]}), os.path.join(table, "part-0.parquet"))
>>> _ = pq.write_table(pa.table({"id": [3], "city": ["Rome"]}), os.path.join(table, "part-1.parquet"))
>>> schema = {"type": "struct", "fields": [
...     {"name": "id", "type": "long", "nullable": False},
...     {"name": "city", "type": "string", "nullable": True},
... ]}
>>> log0 = os.path.join(table, "_delta_log", "00000000000000000000.json")
>>> log1 = os.path.join(table, "_delta_log", "00000000000000000001.json")
>>> with open(log0, "w") as f:
...     _ = f.write(json.dumps({"protocol": {"minReaderVersion": 1, "minWriterVersion": 2}}) + "\n")
...     _ = f.write(json.dumps({"metaData": {"id": "t", "format": {"provider": "parquet", "options": {}},
...                                           "schemaString": json.dumps(schema), "partitionColumns": [],
...                                           "configuration": {}, "createdTime": 0}}) + "\n")
...     _ = f.write(json.dumps({"add": {"path": "part-0.parquet", "partitionValues": {},
...                                      "size": os.path.getsize(os.path.join(table, "part-0.parquet")),
...                                      "modificationTime": 0, "dataChange": True}}) + "\n")
>>> with open(log1, "w") as f:
...     _ = f.write(json.dumps({"add": {"path": "part-1.parquet", "partitionValues": {},
...                                      "size": os.path.getsize(os.path.join(table, "part-1.parquet")),
...                                      "modificationTime": 0, "dataChange": True}}) + "\n")
>>> os.utime(log0, (1.0, 1.0))   # without in-commit timestamps, a commit's time is its log file's time
>>> os.utime(log1, (2.0, 2.0))
>>> print(pm.scan_delta(table).filter(pm.col("id") > 1).collect().to_pylist())
[{'id': 2, 'city': 'Lima'}, {'id': 3, 'city': 'Rome'}]
>>> print(pm.read_delta(table, version=0).to_pylist())
[{'id': 1, 'city': 'Oslo'}, {'id': 2, 'city': 'Lima'}]
>>> print(pm.read_delta(table, at="1970-01-01T00:00:01.500Z").to_pylist())
[{'id': 1, 'city': 'Oslo'}, {'id': 2, 'city': 'Lima'}]
```

See [Delta Lake](../formats/delta.md) for the log format, deletion vectors, column mapping and file
skipping.

## File paths in `pm.sql`

A keyword argument of `pm.sql` may also be a path: one ending in `.parquet` is read as Parquet, any
other path as CSV, and a Delta table folder as a Delta table. `pm.DeltaTable(path, version=..., at=...)`
names one version of a Delta table:

```{doctest}
>>> with tempfile.TemporaryDirectory(dir="/tmp") as d2:
...     csv = os.path.join(d2, "orders.csv")
...     with open(csv, "w") as f:
...         _ = f.write("city,qty\nOslo,2\nLima,5\nOslo,3\n")
...     parquet = os.path.join(d2, "orders.parquet")
...     _ = pq.write_table(pa.table({"city": ["Oslo", "Lima"], "qty": [2, 5]}), parquet)
...     print(pm.sql("SELECT city, sum(qty) AS total FROM sales GROUP BY city ORDER BY city", sales=csv).to_arrow().to_pydict())
...     print(pm.sql("SELECT count(*) AS n FROM orders", orders=parquet).to_arrow().to_pydict())
{'city': ['Lima', 'Oslo'], 'total': [5, 5]}
{'n': [2]}
```

```{doctest}
>>> print(pm.sql("SELECT city FROM events WHERE id = 3", events=pm.DeltaTable(table)).to_arrow().to_pydict())
{'city': ['Rome']}
>>> print(pm.sql("SELECT count(*) AS n FROM events", events=pm.DeltaTable(table, version=0)).to_arrow().to_pydict())
{'n': [2]}
>>> import shutil
>>> shutil.rmtree(d)
```

## Which one to use

| You want | Use |
|---|---|
| a lazy frame over a file or table folder, to keep chaining | `pm.scan_csv` / `pm.scan_parquet` / `pm.scan_delta` |
| the rows in a `DataFrame` right away | `pm.read_csv` / `pm.read_parquet` / `pm.read_delta` |
| a file as a table in a `pm.sql` query | pass the path as a keyword argument |
| an older Delta snapshot in a query | `pm.DeltaTable(path, version=...)` / `at=...` |
