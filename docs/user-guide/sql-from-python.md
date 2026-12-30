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
`.parquet` is read as Parquet, any other path as CSV, and the folder of a Delta Lake table (the one with a
`_delta_log` folder) is queried as a Delta table. `pm.DeltaTable(path, version=3)` reads an older commit
of one, and `pm.DeltaTable(path, at="2026-01-31T12:00:00Z")` the newest one committed at a time.

```python
pm.sql("SELECT count(*) FROM trips", trips="data/trips.parquet")
pm.sql("SELECT count(*) FROM events", events="data/events")                  # a Delta table folder
pm.sql("SELECT count(*) FROM events", events=pm.DeltaTable("data/events", version=3))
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

A `Result` holds the rows in the engine, in the batches the query made, until you take them:

- `columns` describes it without taking the rows, and `num_rows` counts them, which runs the rest of
  the query;
- `to_arrow()` returns a `pyarrow.Table` and keeps it, so you can call it again;
- `to_pandas()` returns a `pandas.DataFrame`;
- `to_reader()` returns a `pyarrow.RecordBatchReader` that takes one batch at a time from the engine,
  which frees each batch as you take it. When the query ends in a plain `SELECT ... FROM ... WHERE`
  or a join, without `ORDER BY`, `GROUP BY` or `LIMIT`, the engine makes each batch as you ask for it,
  so a result larger than `memory_limit` fits. Any library that reads the Arrow PyCapsule interface
  (`__arrow_c_stream__`) reads the result the same way, for example `pyarrow.table(result)`;
- passing it to another `pm.sql` call uses it as a table, without going through pyarrow.

```{doctest}
>>> pm.sql("SELECT city FROM totals WHERE total > 4").num_rows
2
>>> sum(batch.num_rows for batch in pm.sql("SELECT city FROM orders").to_reader())
3
```

The batches of a reader or a stream can be taken once. After that the result has no rows left:
`to_arrow()`, `to_reader()` and using it as a table raise `SqlError`. Call `to_arrow()` first to keep
the rows.

Converting needs pyarrow; queries over files return a `Result` without it. Every query reads its
inputs again, and in-memory tables are copied into the engine and the result is copied out (see
[interop](../internals/interop.md#limits)).

`pm.sql` runs one row-returning statement per call; statements that would change a session are
refused with an error that says so — see [Statements](statements.md).
