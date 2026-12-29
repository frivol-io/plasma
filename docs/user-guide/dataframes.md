# Dataframes from Python

A `LazyFrame` is a lazy dataframe: `select`, `filter`, `sort`, `limit` and `group_by` build a logical
plan in the Blood engine — nothing is translated to SQL — and `collect()` runs it on all cores and
returns a `pyarrow.Table`.

```{doctest}
>>> import plasma as pm
>>> import pyarrow as pa
>>> orders = pa.table({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
>>> big = pm.from_arrow(orders).filter(pm.col("qty") > 2)
>>> big.select(pm.col("city"), (pm.col("qty") * 2).alias("double")).sort(pm.col("double").desc()).collect().to_pydict()
{'city': ['Lima', 'Oslo'], 'double': [10, 6]}
```

## Where frames come from

- `pm.from_arrow(table)` takes a `pyarrow.Table` or `RecordBatch`, or any object with
  `__arrow_c_stream__`;
- `pm.from_pandas(df)` takes a `pandas.DataFrame`;
- `pm.scan_csv(path)` and `pm.scan_parquet(path)` scan a file lazily; `pm.read_csv(path)` and
  `pm.read_parquet(path)` read one right away.

```{doctest}
>>> import plasma as pm
>>> pm.from_pandas(__import__("pandas").DataFrame({"a": [1, 2]})).collect().num_rows
2
```

## Expressions

`pm.col("name")` is a column and `pm.lit(value)` a literal — null, bool, int, float or text.
Expressions combine with the operators `+ - * / %`, the comparisons `= <> < <= > >=`, and `& | ~`
for and, or, not. `expr.alias("name")` names a column in a select list, `expr.cast("text")` casts it
like `CAST(expr AS text)`, and `expr.desc()` sorts descending in `sort`.

In a `group_by(...).agg(...)` the aggregates are `pm.sum`, `pm.min`, `pm.max`, `pm.avg` and
`pm.count`:

```{doctest}
>>> import plasma as pm
>>> import pyarrow as pa
>>> orders = pa.table({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
>>> pm.from_arrow(orders).group_by(pm.col("city")).agg(pm.sum(pm.col("qty")).alias("total"), pm.count().alias("n")).sort(pm.col("city")).collect().to_pydict()
{'city': ['Lima', 'Oslo'], 'total': [5, 5], 'n': [1, 2]}
```

`limit(count, offset)` keeps at most `count` rows after skipping `offset`:

```{doctest}
>>> import plasma as pm
>>> import pyarrow as pa
>>> pm.from_arrow(pa.table({"a": [1, 2, 3]})).limit(1, offset=1).collect().to_pydict()
{'a': [2]}
```

A name that does not exist is an error that names the columns that do:

```{doctest}
>>> import plasma as pm
>>> import pyarrow as pa
>>> pm.from_arrow(pa.table({"a": [1]})).select(pm.col("nope")).collect()
Traceback (most recent call last):
  ...
plasma._sql.SqlError: column nope does not exist; the columns here are a
```
