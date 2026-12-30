# Quickstart

This page runs one query in SQL, the same kind of query with dataframes, and then reads and writes a
file. [Install Plasma](../getting-started.md#install) first.

```{testsetup}
import os, shutil, tempfile
folder, start = tempfile.mkdtemp(), os.getcwd()
os.chdir(folder)
with open("orders.csv", "w") as f:
    _ = f.write("city,qty\nOslo,2\nLima,5\nOslo,3\n")
```

## Query with SQL

Name your variables in the query. Plasma finds them:

```{doctest}
>>> import pyarrow as pa
>>> import plasma as pm
>>> orders = pa.table({
...     "city": ["Oslo", "Lima", "Oslo"],
...     "qty": [2, 5, 3],
... })
>>> totals = pm.sql("""
...     SELECT city, sum(qty) AS total
...     FROM orders
...     GROUP BY city
...     ORDER BY city
... """)
>>> totals.to_arrow().to_pydict()
{'city': ['Lima', 'Oslo'], 'total': [5, 5]}
```

You can use a result as a table in the next query, here to join it:

```{doctest}
>>> countries = pa.table({
...     "city": ["Oslo", "Lima"],
...     "country": ["Norway", "Peru"],
... })
>>> pm.sql("""
...     SELECT country, total
...     FROM totals
...     JOIN countries USING (city)
...     ORDER BY country
... """).to_arrow().to_pydict()
{'country': ['Norway', 'Peru'], 'total': [5, 5]}
```

More: [SQL from Python](sql-from-python.md).

## Query with dataframes

`lazy()` starts a query. Add steps, then call `collect()` to run it:

```{doctest}
>>> orders = pm.DataFrame({
...     "city": ["Oslo", "Lima", "Oslo"],
...     "qty": [2, 5, 3],
... })
>>> large = orders.lazy().filter(pm.col("qty") > 2)
>>> large.collect().to_pylist()
[{'city': 'Lima', 'qty': 5}, {'city': 'Oslo', 'qty': 3}]
```

More: [Dataframes from Python](dataframes.md).

## Read a file

`scan_csv` starts a query on a file. Plasma reads the file when you call `collect()`:

```{doctest}
>>> large = pm.scan_csv("orders.csv").filter(pm.col("qty") > 2)
>>> large.collect().to_pylist()
[{'city': 'Lima', 'qty': 5}, {'city': 'Oslo', 'qty': 3}]
```

More: [Reading data](reading-data.md), also for Parquet and Delta Lake.

## Write a file

```{doctest}
>>> large.sink_parquet("large_orders.parquet")
>>> pm.read_parquet("large_orders.parquet").to_pylist()
[{'city': 'Lima', 'qty': 5}, {'city': 'Oslo', 'qty': 3}]
```

More: [Writing data](writing-data.md).

## When something goes wrong

Every error is a `pm.SqlError`, with a message that says what to do. See [Errors](errors.md).

```{testcleanup}
os.chdir(start)
shutil.rmtree(folder)
```
