# SQL from Python

`pm.sql` runs a SQL query and returns a `Result`:

```{doctest}
>>> import plasma as pm
>>> import pyarrow as pa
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
>>> totals
<plasma.Result: 2 rows, columns city, total>
>>> totals.to_arrow().to_pydict()
{'city': ['Lima', 'Oslo'], 'total': [5, 5]}
```

One call runs one query. See [Statements](statements.md) for what else is possible.

## Where tables come from

For each table name in the query, Plasma looks in this order:

1. the keyword arguments of `pm.sql`
2. the local variables of the function that calls `pm.sql`
3. the global variables

So a keyword argument wins over a variable with the same name:

```{doctest}
>>> other = pa.table({"city": ["Rome"], "qty": [7]})
>>> pm.sql(
...     "SELECT city FROM orders", orders=other
... ).to_arrow().to_pydict()
{'city': ['Rome']}
```

## What can be a table

| Kind | How to pass it |
|---|---|
| `pandas.DataFrame`, `pyarrow.Table`, `pyarrow.RecordBatch` | variable or keyword argument |
| a plasma `DataFrame` or `LazyFrame` | variable or keyword argument |
| The `Result` of an earlier query | variable or keyword argument |
| Any object with `__arrow_c_stream__` | variable or keyword argument |
| A Parquet file | its path, ending in `.parquet`, as a keyword argument |
| A CSV file | its path as a keyword argument |
| A Delta Lake table | the path of its folder as a keyword argument |
| An older version of a Delta table | `pm.DeltaTable(path, version=3)` or `at=` with a time |

A `LazyFrame` is planned into the query like a view: its plan takes the place of the table, so the
frame and the query optimize and run together and the frame is never collected first. A `LazyFrame`
passed to a connection's `sql` is collected, as a connection runs whole statements.

```python
pm.sql("SELECT count(*) FROM trips", trips="data/trips.parquet")

# A Delta table, and an older version of it
pm.sql("SELECT count(*) FROM events", events="data/events")
old = pm.DeltaTable("data/events", version=3)
pm.sql("SELECT count(*) FROM events", events=old)
```

## Names with capitals

SQL turns names into lower case. Put a name with capitals in double quotes:

```{doctest}
>>> Orders = pa.table({"qty": [3]})
>>> pm.sql('SELECT qty FROM "Orders"').to_arrow().to_pydict()
{'qty': [3]}
```

## Results

| To get | Use |
|---|---|
| a `pyarrow.Table` | `to_arrow()` |
| a `pandas.DataFrame` | `to_pandas()` |
| the rows in batches, for a large result | `to_reader()` |
| the column names | `columns` |
| the number of rows | `num_rows` |

`to_reader()` returns a `pyarrow.RecordBatchReader`. It frees each batch once you have taken it:

```{doctest}
>>> reader = pm.sql("SELECT city FROM orders").to_reader()
>>> sum(batch.num_rows for batch in reader)
3
```

You can read the batches only once. To use the rows again, call `to_arrow()` first; it keeps them.

:::{note}
For a plain `SELECT ... FROM ... WHERE` or a join, `to_reader()` makes each batch when you ask for it,
so the result can be larger than the [memory limit](memory.md). With `ORDER BY`, `GROUP BY` or `LIMIT`,
Plasma finishes the query first.
:::

## Good to know

- Every query reads its tables again. Nothing is cached between queries.
- Tables in memory are copied into Plasma, and results are copied out. See
  [interop](../internals/interop.md#limits).
- `to_arrow()`, `to_pandas()` and `to_reader()` need pyarrow. Queries on files work without it.
- You can run queries from several Python threads at once.
