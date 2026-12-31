# Dataframes from Python

Plasma has two kinds of dataframe:

- A **`LazyFrame`** is a query that has not run yet. Methods such as `filter` and `sort` add a step.
  `collect()` runs the query and returns a `DataFrame`.
- A **`DataFrame`** holds rows. Call `lazy()` on it to start a query.

```{doctest}
>>> import plasma as pm
>>> orders = pm.DataFrame({
...     "city": ["Oslo", "Lima", "Oslo"],
...     "qty": [2, 5, 3],
... })
>>> query = (
...     orders.lazy()
...     .filter(pm.col("qty") > 2)
...     .select(pm.col("city"), (pm.col("qty") * 2).alias("double"))
...     .sort(pm.col("double").desc())
... )
>>> query.collect().to_pylist()
[{'city': 'Lima', 'double': 10}, {'city': 'Oslo', 'double': 6}]
```

## Make a dataframe

| From | Start a query (`LazyFrame`) | Read all rows now (`DataFrame`) |
|---|---|---|
| a dict of columns or a list of rows | `pm.DataFrame(data).lazy()` | `pm.DataFrame(data)` |
| an Arrow table | `pm.from_arrow(table)` | `pm.from_arrow(table).collect()` |
| a pandas DataFrame | `pm.from_pandas(df)` | `pm.from_pandas(df).collect()` |
| a CSV file | `pm.scan_csv(path)` | `pm.read_csv(path)` |
| a Parquet file | `pm.scan_parquet(path)` | `pm.read_parquet(path)` |
| a Delta Lake table | `pm.scan_delta(path)` | `pm.read_delta(path)` |

For files, prefer the `scan_` functions: Plasma then reads only what the query needs.
See [Reading data](reading-data.md).

## Write expressions

| To | Write |
|---|---|
| use a column | `pm.col("qty")` |
| use a fixed value | `pm.lit(5)` |
| calculate | `+` `-` `*` `/` `%` |
| compare | `==` `!=` `<` `<=` `>` `>=` |
| combine conditions | `&` (and), `\|` (or), `~` (not) |
| name the result | `.alias("total")` |
| change the type | `.cast("text")` |
| sort from high to low | `.desc()` |

Put parentheses around each condition: `(pm.col("a") > 1) & (pm.col("b") < 5)`.

## Group and aggregate

Use `pm.sum`, `pm.min`, `pm.max`, `pm.avg` and `pm.count` in `agg`:

```{doctest}
>>> per_city = (
...     orders.lazy()
...     .group_by(pm.col("city"))
...     .agg(
...         pm.sum(pm.col("qty")).alias("total"),
...         pm.count().alias("orders"),
...     )
...     .sort(pm.col("city"))
... )
>>> per_city.collect().to_pylist()
[{'city': 'Lima', 'total': 5, 'orders': 1},
 {'city': 'Oslo', 'total': 5, 'orders': 2}]
```

## Take some of the rows

`limit(count, offset)` skips `offset` rows and returns the next `count`:

```{doctest}
>>> numbers = pm.DataFrame({"a": [1, 2, 3]})
>>> numbers.lazy().limit(1, offset=1).collect().to_pylist()
[{'a': 2}]
```

## Get the rows out

| To get | Use |
|---|---|
| a list of dicts | `to_pylist()` |
| a `pyarrow.Table` | `to_arrow()` |
| a `pandas.DataFrame` | `to_pandas()` |
| the rows into any Arrow tool, one batch at a time | `__arrow_c_stream__` (e.g. `pa.table(df)`) |
| the first `n` rows, as a `DataFrame` | `head(n)` |
| the column names, or the number of rows and columns | `columns`, `shape` |

`to_arrow()`, `to_pandas()` and `__arrow_c_stream__()` take the rows out of the `DataFrame`, so you cannot use it afterwards. On a `LazyFrame`, `to_arrow()`, `to_pandas()` and `__arrow_c_stream__()` run the query first. You can run a `LazyFrame` as often as you like, unless it started from a `DataFrame` whose rows were taken out.

To write a file, see [Writing data](writing-data.md).

## Arrow and pandas

Frames cross to Arrow and pandas through the Arrow C Data Interface, and the rows are shared, not
copied, on the way out:

```{doctest}
>>> import plasma as pm
>>> import pyarrow as pa
>>> import pandas as pd
>>> orders = pm.DataFrame({
...     "city": ["Oslo", "Lima", "Oslo"],
...     "qty": [2, 5, 3],
... })
>>> per_city = (
...     orders.lazy()
...     .group_by(pm.col("city"))
...     .agg(pm.sum(pm.col("qty")).alias("total"))
...     .sort(pm.col("city"))
... )
>>> per_city.to_arrow().to_pydict()
{'city': ['Lima', 'Oslo'], 'total': [5, 5]}
```

`to_pandas()` goes through Arrow to a pandas `DataFrame`:

```{doctest}
>>> per_city.to_pandas()
   city  total
0  Lima      5
1  Oslo      5
```

Any Arrow-based tool can read a frame through the PyCapsule interface — `pa.table(...)`,
`pa.RecordBatchReader.from_stream(...)`, or the frame as a table in `pm.sql`:

```{doctest}
>>> pa.table(orders.lazy().filter(pm.col("qty") > 2)).to_pydict()
{'city': ['Lima', 'Oslo'], 'qty': [5, 3]}
>>> pm.sql("SELECT city FROM t WHERE qty > 2 ORDER BY city", t=orders.lazy()).to_arrow().to_pylist()
[{'city': 'Lima'}, {'city': 'Oslo'}]
```

And the other way in, with `from_arrow()` (a `pyarrow` table, a pandas `DataFrame`, another plasma
frame, or anything with `__arrow_c_stream__`), `from_pandas()`, or the `DataFrame` constructor:

```{doctest}
>>> pm.from_arrow(pa.table({"a": [1, 2]})).collect().to_pylist()
[{'a': 1}, {'a': 2}]
>>> pm.from_pandas(pd.DataFrame({"a": [3, 4]})).collect().to_pylist()
[{'a': 3}, {'a': 4}]
>>> pm.DataFrame(pa.table({"a": [5]})).to_pylist()
[{'a': 5}]
```

Notes:

- `to_arrow()`, `to_pandas()`, `__arrow_c_stream__()`, `from_arrow()` and `from_pandas()` need
  pyarrow; `from_pandas()` and `to_pandas()` also need pandas.
- Plasma stores text as Arrow string views, so `to_arrow()` gives `string_view` columns for text.
- Nested columns (lists, structs, maps) round-trip through the C API, but frames do not support
  them yet; keep them out of `from_arrow` tables for now.
- Reading a `DataFrame` out (`to_arrow()`, `to_pandas()`, `__arrow_c_stream__()`) uses it up: run
  the query again to read it twice.

## See what a query will do

`explain()` shows the plan without running the query. See [Inspecting queries](inspecting-queries.md).

```{doctest}
>>> print(numbers.lazy().filter(pm.col("a") > 1).explain())
Logical plan
...
```
