# Writing data: sinks

A lazy frame writes itself batch by batch with `sink_csv(path)` or `sink_parquet(path)`, so a result
larger than memory is written as it is produced. The functions `pm.write_csv(data, path)` and
`pm.write_parquet(data, path)` take anything frame-like — a `DataFrame`, a `LazyFrame`, a dict of
columns, a pyarrow table or a pandas `DataFrame` — and `DataFrame.write_csv(path)` /
`DataFrame.write_parquet(path)` are the same on an eager frame. All examples create their files
under `/tmp`.

## CSV

`sink_csv` and `write_csv` write a header row and one line per row, RFC 4180 quoted where needed.
Writing to a path replaces the file:

```{doctest}
>>> import os, tempfile
>>> import plasma as pm
>>> d = tempfile.mkdtemp(dir="/tmp")
>>> out = os.path.join(d, "orders.csv")
>>> pm.write_csv({"city": ["Oslo", "Lima"], "qty": [2, 5]}, out)
>>> open(out).read()
'city,qty\nOslo,2\nLima,5\n'
>>> pm.read_csv(out).to_pylist()
[{'city': 'Oslo', 'qty': 2}, {'city': 'Lima', 'qty': 5}]
>>> pm.write_csv({"a": [1]}, out)      # writing again replaces the file
>>> pm.read_csv(out).to_pylist()
[{'a': 1}]
```

## Parquet

`write_parquet` and `sink_parquet` write a single Parquet file. A lazy frame is a natural input —
the plan runs once, while the result is written:

```{doctest}
>>> lf = (
...     pm.DataFrame({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]}).lazy()
...     .group_by(pm.col("city")).agg(pm.sum(pm.col("qty")).alias("total"))
...     .sort(pm.col("city"))
... )
>>> out = os.path.join(d, "totals.parquet")
>>> pm.write_parquet(lf, out)
>>> pm.read_parquet(out).to_pylist()
[{'city': 'Lima', 'total': 5}, {'city': 'Oslo', 'total': 5}]
```

## Sinks on a lazy frame

`sink_csv` and `sink_parquet` run the frame and stream the batches to the file; `write_csv` /
`write_parquet` are the same call with the frame built from `data` first. A `DataFrame` writes with
`write_csv` / `write_parquet`:

```{doctest}
>>> out_csv = os.path.join(d, "totals.csv")
>>> lf.sink_csv(out_csv)
>>> open(out_csv).read()
'city,total\nLima,5\nOslo,5\n'
>>> out_parquet = os.path.join(d, "frame.parquet")
>>> pm.DataFrame({"a": [1, 2]}).write_parquet(out_parquet)
>>> pm.read_parquet(out_parquet).to_pylist()
[{'a': 1}, {'a': 2}]
```

Any frame-like input works, including pyarrow and pandas, which are converted at the edge:

```{doctest}
>>> import pyarrow as pa
>>> pa_out = os.path.join(d, "from_arrow.csv")
>>> pm.write_csv(pa.table({"x": [9]}), pa_out)
>>> pm.read_csv(pa_out).to_pylist()
[{'x': 9}]
>>> import shutil
>>> shutil.rmtree(d)
```

## What there is not (yet)

There is no Delta Lake write from Python yet: creating, appending to and changing Delta tables is a
Blood API of `plasma.formats.delta` (see [Delta Lake](../formats/delta.md)), and the SQL statements
that write tables — `CREATE TABLE AS`, `INSERT INTO`, `COPY` — run on an engine session, not in
`pm.sql`; see [Statements](statements.md). To move data into a Delta table, write a Parquet file
with a sink and add it to the table's log from Blood.
