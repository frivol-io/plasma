# Errors in queries

Plasma checks the names and types of a whole query before it reads any data. An error says what is
wrong and what to do about it, and carries the position of the text it is about. Plasma reports the
first error it finds; fix it and run the query again.

The examples use a table `orders` with `id`, `customer_id`, `price` and `placed_on`, and a table
`customers` with `id` and `name`.

## Reading an error from Python

Every failure of `pm.sql`, a lazy frame or a sink is one exception type, `pm.SqlError` (a
`ValueError`), whose message says what went wrong and what to do about it:

```{doctest}
>>> import plasma as pm
>>> isinstance(pm.SqlError("x"), ValueError)
True
```

The common ones, as they print:

```{doctest}
>>> import pyarrow as pa
>>> def fails(query, **tables):
...     try:
...         pm.sql(query, **tables)
...     except pm.SqlError as e:
...         print(e)
>>> orders = pa.table({"id": [1], "customer_id": [2], "price": [1.5], "placed_on": ["2024-01-01"]})
>>> customers = pa.table({"id": [2], "name": ["Ada"]})
>>> fails("SELECT prise FROM orders", orders=orders)          # a typo suggests the closest name
column prise does not exist; did you mean price?
>>> fails("SELECT price FROM ordres", orders=orders)
table ordres does not exist; did you mean orders?. Plasma looked for `ordres` in the keyword arguments of pm.sql, then in the caller's local and global variables; pass it as a keyword argument or name a variable after it
>>> fails("SELECT summ(price) FROM orders", orders=orders)
function summ does not exist; did you mean sum?
>>> fails("SELECT amount FROM orders", orders=orders)          # nothing close: the columns there are listed
column amount does not exist; the columns here are id, customer_id, price, placed_on
>>> fails("SELECT id FROM orders JOIN customers ON customer_id = customers.id", orders=orders, customers=customers)
column id is ambiguous; it can be orders.id or customers.id
>>> fails("SELECT 1 FROM orders WHERE price", orders=orders)   # WHERE needs a boolean
WHERE needs a boolean, not double precision; write a comparison, for example x <> 0
>>> fails("SELECT sum(name) FROM customers", customers=customers)
sum takes one number, not text; change the arguments, or convert them with CAST(... AS type)
```

A name that is found nowhere says where Plasma looked:

```{doctest}
>>> pm.sql("SELECT * FROM shipments")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: table shipments does not exist, ... Plasma looked for `shipments` in the keyword arguments of pm.sql, then in the caller's local and global variables; pass it as a keyword argument or name a variable after it
```

Names in SQL are lower case unless quoted, so a variable with capitals needs double quotes:

```{doctest}
>>> Orders = pa.table({"qty": [3]})
>>> pm.sql('SELECT qty FROM "Orders"').to_arrow().to_pydict()
{'qty': [3]}
```

The dataframe API raises the same `SqlError`:

```{doctest}
>>> pm.DataFrame({"a": [1]}).lazy().select(pm.col("nope")).collect()
Traceback (most recent call last):
  ...
plasma._sql.SqlError: column nope does not exist; the columns here are a
```

Some errors only appear when the query runs, because the text has to become another type or a
value has to be computed: division by zero, a cast that does not parse, an overflow:

```{doctest}
>>> pm.sql("SELECT 1 / 0 AS x")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: division by zero
>>> pm.sql("SELECT CAST('yesterday' AS date) AS d")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: cannot cast 'yesterday' to Date32; use TRY_CAST to get NULL instead
```

## Names that do not exist

A misspelled name suggests the closest one:

| Query | Points at | Message |
|---|---|---|
| `SELECT prise FROM orders` | `prise` | column prise does not exist; did you mean price? |
| `SELECT o.prise FROM orders AS o` | `prise` | column o.prise does not exist; did you mean o.price? |
| `SELECT price FROM ordres` | `ordres` | table ordres does not exist; did you mean orders? |
| `SELECT summ(price) FROM orders` | `summ` | function summ does not exist; did you mean sum? |
| `SELECT amount FROM orders` | `amount` | column amount does not exist; the columns here are id, customer_id, price, placed_on |

If nothing is close, the message lists up to eight names. Common causes:

- **Upper case.** Names are turned to lower case unless you quote them, so a column `CustomerId` from
  a file needs double quotes: `SELECT \"CustomerId\"`.
- **Text in double quotes.** `WHERE name = \"Ada\"` looks for a column called `Ada`. Text takes single
  quotes: `WHERE name = 'Ada'`.
- **A table that has an alias.** After `FROM orders AS o`, write `o.price`, not `orders.price`.

## Names that are ambiguous

A column name that more than one table has needs its table in front. The message lists the candidates:

```sql
SELECT id FROM orders JOIN customers ON customer_id = customers.id;
```

```text
column id is ambiguous; it can be orders.id or customers.id
```

`JOIN customers USING (id)` and `NATURAL JOIN` merge the column of both sides, so the bare name `id` then
works. Using one table twice needs an alias for each use:

```text
table name orders is used twice in FROM; give each use its own alias, for example orders AS orders2
```

## Joins

An `ON` condition can only use the tables that its `JOIN` joins. A comma joins last, so here the condition
cannot see `orders`:

```sql
SELECT * FROM orders, customers JOIN regions ON orders.id = regions.id;
```

Write `orders CROSS JOIN customers JOIN ...`, or move the condition to `WHERE`.

## Types

Plasma converts a value only if that cannot lose anything; see [data types](../sql/data-types.md#casts).
Everything else needs a `CAST`:

| Query | Message |
|---|---|
| `SELECT 1 FROM orders WHERE price` | WHERE needs a boolean, not decimal(10, 2); write a comparison, for example x <> 0 |
| `SELECT id = name FROM customers` | integer and text have no common type; add an explicit cast, for example CAST(\<text value\> AS integer) |
| `SELECT sum(name) FROM customers` | sum takes one number, not text; change the arguments, or convert them with CAST(... AS type) |

## Aggregates

`WHERE`, `ON` and `GROUP BY` work on single rows, so they cannot call `sum`, `count` and other aggregates.
Filter on an aggregate with `HAVING`:

```sql
SELECT customer_id FROM orders GROUP BY customer_id HAVING sum(price) > 1000;
```

## Errors that come later

Text that has to become another type is converted when the query runs, so `placed_on = 'yesterday'`
passes these checks and fails after them. So do division by zero and numbers that get too large.

## Rows that were taken already

A `DataFrame`'s rows are taken out by `to_arrow()` or `to_pandas()`, and a `Result`'s batches can be
read once; using them again is an error that says to run the query again or to call `to_arrow()`
first:

```{doctest}
>>> df = pm.DataFrame({"a": [1, 2]})
>>> _ = df.to_arrow()
>>> df.to_pylist()
Traceback (most recent call last):
  ...
plasma._sql.SqlError: this DataFrame's rows were already taken by to_arrow() or to_pandas(); run the query again instead of reusing it
>>> r = pm.sql("SELECT 1 AS one")
>>> _ = list(r.to_reader())
>>> r.to_arrow()
Traceback (most recent call last):
  ...
plasma._sql.SqlError: the rows of this result have been read already; call to_arrow() first to keep them
```
