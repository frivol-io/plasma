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
| the first `n` rows, as a `DataFrame` | `head(n)` |
| the column names, or the number of rows and columns | `columns`, `shape` |

`to_arrow()` and `to_pandas()` take the rows out of the `DataFrame`, so you cannot use it afterwards.

To write a file, see [Writing data](writing-data.md).

## See what a query will do

`explain()` shows the plan without running the query. See [Inspecting queries](inspecting-queries.md).

```{doctest}
>>> print(numbers.lazy().filter(pm.col("a") > 1).explain())
Logical plan
...
```
