# Quickstart

Install Plasma:

```sh
pip install blood-plasma
```

:::{note}
Plasma is **pre-alpha** and the package is not on PyPI yet; the name `blood-plasma` is reserved
for it. To build from a checkout, follow the commands in
[`AGENTS.md`](https://github.com/frivol-io/plasma/blob/main/AGENTS.md#commands).
:::

Then import it as `plasma`:

```{doctest}
>>> import plasma as pm
>>> pm.__version__
'0.0.0'
```

## Your first query: `pm.sql`

`pm.sql` runs one SQL statement on all cores and returns its rows as a `Result`. Tables are named in
the query and found among the keyword arguments of the call, then the variables of the caller:

```{doctest}
>>> import pyarrow as pa
>>> orders = pa.table({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
>>> r = pm.sql("SELECT city, sum(qty) AS total FROM orders GROUP BY city ORDER BY city")
>>> r
<plasma.Result: 2 rows, columns city, total>
>>> r.num_rows, r.columns
(2, ['city', 'total'])
>>> r.to_arrow().to_pydict()
{'city': ['Lima', 'Oslo'], 'total': [5, 5]}
```

Queries join, aggregate and sort; a result of an earlier query is a table for the next one. See
[SQL from Python](sql-from-python.md) for how tables are found and what a `Result` can do.

```{doctest}
>>> items = pa.table({"item": ["a", "b"], "label": ["Apple", "Banana"]})
>>> trips = pa.table({"city": ["Oslo", "Lima"], "item": ["a", "b"], "qty": [2, 5]})
>>> pm.sql("SELECT o.city, i.label, o.qty FROM trips o JOIN items i ON o.item = i.item ORDER BY o.city").to_arrow().to_pydict()
{'city': ['Lima', 'Oslo'], 'label': ['Banana', 'Apple'], 'qty': [5, 2]}
```

## Your first lazy frame

The dataframe API builds frames from native objects — `pm.DataFrame({...})` takes a dict of columns —
and keeps them in the engine. Arrow and pandas appear only at the edges, when you ask for them with
`to_arrow()`/`to_pandas()`. A `LazyFrame` is lazy: `filter`, `select`, `sort` and `group_by` build a
plan, and `collect()` runs it:

```{doctest}
>>> orders = pm.DataFrame({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
>>> lf = orders.lazy().filter(pm.col("qty") > 2).select(pm.col("city"), (pm.col("qty") * 2).alias("double"))
>>> lf.collect().to_pylist()
[{'city': 'Lima', 'double': 10}, {'city': 'Oslo', 'double': 6}]
```

See [Dataframes](dataframes.md) for the full tour of expressions, aggregation and sorting.

## A file

Scan a CSV file into a lazy frame and run it (the file is created under `/tmp` here; point the path
at your own data in real use):

```{doctest}
>>> import os, tempfile
>>> with tempfile.TemporaryDirectory(dir="/tmp") as d:
...     csv = os.path.join(d, "orders.csv")
...     with open(csv, "w") as f:
...         _ = f.write("city,qty\nOslo,2\nLima,5\nOslo,3\n")
...     print(pm.scan_csv(csv).filter(pm.col("qty") > 2).collect().to_pylist())
[{'city': 'Lima', 'qty': 5}, {'city': 'Oslo', 'qty': 3}]
```

CSV, Parquet and Delta Lake tables are scan sources; see [Reading data](reading-data.md). Write
results with the sinks in [Writing data](writing-data.md).

## What to read next

- [SQL from Python](sql-from-python.md): how `pm.sql` finds tables, and the `Result` API
- [Dataframes](dataframes.md): `DataFrame`/`LazyFrame`, expressions, aggregation
- [Reading data](reading-data.md): scans of CSV, Parquet and Delta Lake
- [Writing data](writing-data.md): CSV and Parquet sinks
- [Statements](statements.md): what `pm.sql` runs and what it refuses
- [Inspecting queries](inspecting-queries.md): `explain()` and reading a plan
- [Intervals and date arithmetic](intervals.md): `INTERVAL` literals in queries
- [Errors](errors.md): how to read what went wrong
- [SQL reference](../sql/index.md), [formats](../formats/index.md) and [Python API reference](../api/index.md)
