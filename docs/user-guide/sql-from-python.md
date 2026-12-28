# SQL from Python

`pm.sql` runs a SQL query on all cores and returns a `Result`. Tables are Python variables: name one in
the query and Plasma finds it.

```{doctest}
>>> import plasma as pm
>>> import pyarrow as pa
>>> orders = pa.table({"city": ["Oslo", "Lima", "Oslo"], "qty": [2, 5, 3]})
>>> totals = pm.sql("SELECT city, sum(qty) AS total FROM orders GROUP BY city ORDER BY city")
>>> totals
<plasma.Result: 2 rows, columns city, total>
>>> totals.to_arrow().to_pydict()
{'city': ['Lima', 'Oslo'], 'total': [5, 5]}
```

## Where tables come from

For each name in the query, Plasma looks in this order:

1. the keyword arguments of `pm.sql`;
2. the local variables of the function that calls `pm.sql`;
3. its global variables.

A keyword argument therefore wins over a variable with the same name:

```{doctest}
>>> other = pa.table({"city": ["Rome"], "qty": [7]})
>>> pm.sql("SELECT city FROM orders", orders=other).to_arrow().to_pydict()
{'city': ['Rome']}
```

A table is a `pyarrow.Table` or `RecordBatch`, a `pandas.DataFrame`, a `Result` of an earlier query, or
any object with `__arrow_c_stream__`. A keyword argument may also be a file path: a path ending in
`.parquet` is read as Parquet, any other path as CSV.

```python
pm.sql("SELECT count(*) FROM trips", trips="data/trips.parquet")
```

Names in SQL are lower case unless they are quoted, so a variable with capitals needs double quotes:
`SELECT * FROM "Orders"`. If a name is found nowhere, the error says where Plasma looked:

```{doctest}
>>> pm.sql("SELECT * FROM shipments")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: table shipments does not exist, ... Plasma looked for `shipments` in the keyword arguments of pm.sql, then in the caller's local and global variables; pass it as a keyword argument or name a variable after it
```

## Results

A `Result` holds the rows until you convert them:

- `num_rows` and `columns` describe it without converting;
- `to_arrow()` returns a `pyarrow.Table`;
- `to_pandas()` returns a `pandas.DataFrame`;
- passing it to another `pm.sql` call uses it as a table.

```{doctest}
>>> pm.sql("SELECT city FROM totals WHERE total > 4").num_rows
2
```

Converting needs pyarrow; queries over files return a `Result` without it. Every query reads its
inputs again, and in-memory tables are copied into the engine and the result is copied out (see
[interop](../internals/interop.md#limits)).
