# Dataframes from Python

Plasma has two dataframe objects. A `LazyFrame` is lazy: `select`, `filter`, `sort`, `limit` and
`group_by` build a logical plan in the Blood engine — nothing is translated to SQL — and `collect()`
runs it on all cores and returns a `DataFrame`. A `DataFrame` is eager: the rows of a finished
query, held in the engine's buffers. Arrow and pandas are interop edges only: build frames with
`pm.DataFrame({...})`, take them out with `to_arrow()`/`to_pandas()`.

```{doctest}
>>> import plasma as pm
>>> orders = pm.DataFrame({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
>>> orders.shape
(3, 2)
>>> orders.lazy().filter(pm.col("qty") > 2).select(pm.col("city"), (pm.col("qty") * 2).alias("double")).sort(pm.col("double").desc()).collect().to_pylist()
[{'city': 'Lima', 'double': 10}, {'city': 'Oslo', 'double': 6}]
```

## Where frames come from

- `pm.DataFrame({"city": [...], "qty": [...]})` takes a dict of columns, or a list of row dicts;
- `pm.from_arrow(table)` takes a `pyarrow.Table` or `RecordBatch`, or any object with
  `__arrow_c_stream__`; `pm.from_pandas(df)` takes a `pandas.DataFrame`;
- `pm.scan_csv(path)` and `pm.scan_parquet(path)` scan a file lazily; `pm.read_csv(path)` and
  `pm.read_parquet(path)` read one into a `DataFrame` right away;
- `pm.scan_delta(path)` scans a Delta Lake table lazily and `pm.read_delta(path)` reads one right away,
  both also with `version=` or `at=` for an older commit or a time; see
  [the Delta page](../formats/delta.md#query-a-table-from-sql-and-python).

See [Reading data](reading-data.md) for scans of CSV, Parquet and Delta Lake, including file paths
as tables in `pm.sql`.

```{doctest}
>>> import plasma as pm
>>> pm.DataFrame([{"a": 1}, {"a": 2}]).to_pylist()
[{'a': 1}, {'a': 2}]
```

## Reading a DataFrame out

A `DataFrame` knows its `columns`, its `shape` and its length, and converts on demand:

- `to_pylist()` returns a list of row dicts;
- `to_arrow()` returns a `pyarrow.Table` (needs pyarrow) and `to_pandas()` a `pandas.DataFrame`;
  both take the rows out of the engine, so the frame cannot be reused afterwards;
- `head(n)` returns the first `n` rows as a new `DataFrame`;
- `lazy()` turns it back into a `LazyFrame` to keep chaining operations.

```{doctest}
>>> import plasma as pm
>>> df = pm.DataFrame({"a": [1, 2, 3]})
>>> df.columns, df.shape, len(df)
(['a'], (3, 1), 3)
>>> df.head(2).to_pylist()
[{'a': 1}, {'a': 2}]
```

## Expressions

`pm.col("name")` is a column and `pm.lit(value)` a literal — null, bool, int, float or text.
Expressions combine with the operators `+ - * / %`, the comparisons `= <> < <= > >=`, and `& | ~`
for and, or, not. `expr.alias("name")` names a column in a select list, `expr.cast("text")` casts it
like `CAST(expr AS text)`, and `expr.desc()` (or `sort(key, descending=True)`) sorts descending.

In a `group_by(...).agg(...)` the aggregates are `pm.sum`, `pm.min`, `pm.max`, `pm.avg` and
`pm.count`:

```{doctest}
>>> import plasma as pm
>>> orders = pm.DataFrame({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
>>> orders.lazy().group_by(pm.col("city")).agg(pm.sum(pm.col("qty")).alias("total"), pm.count().alias("n")).sort(pm.col("city")).collect().to_pylist()
[{'city': 'Lima', 'total': 5, 'n': 1}, {'city': 'Oslo', 'total': 5, 'n': 2}]
```

`limit(count, offset)` keeps at most `count` rows after skipping `offset`:

```{doctest}
>>> import plasma as pm
>>> pm.DataFrame({"a": [1, 2, 3]}).lazy().limit(1, offset=1).collect().to_pylist()
[{'a': 2}]
```

## Inspecting a lazy frame

`explain()` prints the logical, optimized and physical plans of a lazy frame without running it — the
same output as SQL `EXPLAIN` of the same query — and `explain(analyze=True)` also runs the frame and
reports what the run produced. See [Inspecting queries](inspecting-queries.md).

```{doctest}
>>> import plasma as pm
>>> pm.DataFrame({"a": [1, 2, 3]}).lazy().filter(pm.col("a") > 1).explain().splitlines()[0]
'Logical plan'
```

## Writing files

`sink_csv(path)` and `sink_parquet(path)` write a lazy frame to a file batch by batch;
`pm.write_csv(data, path)` and `pm.write_parquet(data, path)` (or `df.write_csv(path)` on a
`DataFrame`) take a frame, a lazy frame, a dict of columns, or a pyarrow/pandas table:

```{doctest}
>>> import plasma as pm, tempfile, os
>>> with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
...     path = f.name
>>> pm.write_csv({"city": ["Oslo", "Lima"], "qty": [2, 5]}, path)
>>> pm.read_csv(path).to_pylist()
[{'city': 'Oslo', 'qty': 2}, {'city': 'Lima', 'qty': 5}]
>>> os.unlink(path)
```

See [Writing data](writing-data.md) for the sinks and everything they accept.

## Errors

A name that does not exist is an error that names the columns that do:

```{doctest}
>>> import plasma as pm
>>> pm.DataFrame({"a": [1]}).lazy().select(pm.col("nope")).collect()
Traceback (most recent call last):
  ...
plasma._sql.SqlError: column nope does not exist; the columns here are a
```

See [Errors](errors.md) for the whole list and how to read them.
