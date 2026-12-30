# Errors

When a query fails, Plasma raises `pm.SqlError` with a message that says what is wrong and what to do.
It checks all names and types before it reads any data. It reports the first error it finds, so fix that one
and run the query again.

```{doctest}
>>> import plasma as pm
>>> import pyarrow as pa
>>> orders = pa.table({"id": [1], "price": [1.5]})
>>> try:
...     pm.sql("SELECT prise FROM orders")
... except pm.SqlError as error:
...     print(error)
column prise does not exist; did you mean price?
```

Dataframes raise the same error:

```{doctest}
>>> pm.from_arrow(orders).select(pm.col("nope")).collect()
Traceback (most recent call last):
  ...
plasma._sql.SqlError: column nope does not exist; the columns here
    are id, price
```

The sections below explain the most common errors. They use a table `orders` with `id`, `customer_id`,
`price` and `placed_on`, and a table `customers` with `id` and `name`.

## A table is not found

Plasma looks for a table in the keyword arguments of `pm.sql`, then in your variables. If it finds nothing,
pass the table as a keyword argument or give a variable that name:

```{doctest}
>>> pm.sql("SELECT * FROM shipments")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: table shipments does not exist, ... Plasma
    looked for `shipments` in the keyword arguments of pm.sql, then in
    the caller's local and global variables; pass it as a keyword
    argument or name a variable after it
```

Is the name of your variable written with capitals? Then put it in double quotes in the query:
`SELECT qty FROM "Orders"`.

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
  a file needs double quotes: `SELECT "CustomerId"`.
- **Text in double quotes.** `WHERE name = "Ada"` looks for a column called `Ada`. Text takes single
  quotes: `WHERE name = 'Ada'`.
- **A table that has an alias.** After `FROM orders AS o`, write `o.price`, not `orders.price`.

## Names that are ambiguous

A column name that more than one table has needs its table in front. The message lists the candidates:

```sql
SELECT id
FROM orders
JOIN customers ON customer_id = customers.id;
```

```text
column id is ambiguous; it can be orders.id or customers.id
```

`JOIN customers USING (id)` and `NATURAL JOIN` merge the column of both sides, so the bare name `id` then
works. Using one table twice needs an alias for each use:

```text
table name orders is used twice in FROM; give each use its own
alias, for example orders AS orders2
```

## Joins

An `ON` condition can only use the tables that its `JOIN` joins. A comma joins last, so here the condition
cannot see `orders`:

```sql
SELECT *
FROM orders, customers
JOIN regions ON orders.id = regions.id;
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
SELECT customer_id
FROM orders
GROUP BY customer_id
HAVING sum(price) > 1000;
```

## Errors while the query runs

Some errors depend on the values, so they come after the checks above: a text that cannot become another type,
division by zero, or a number that gets too large.

```{doctest}
>>> pm.sql("SELECT 1 / 0 AS x")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: division by zero
>>> pm.sql("SELECT CAST('yesterday' AS date) AS d")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: cannot cast 'yesterday' to Date32; use
    TRY_CAST to get NULL instead
```

## The rows were already taken

`to_arrow()` and `to_pandas()` take the rows out of a `DataFrame`, and you can read the batches of a `Result`
only once. Keep the table you got, or run the query again:

```{doctest}
>>> df = pm.DataFrame({"a": [1, 2]})
>>> table = df.to_arrow()
>>> df.to_pylist()
Traceback (most recent call last):
  ...
plasma._sql.SqlError: this DataFrame's rows were already taken by
    to_arrow() or to_pandas(); run the query again instead of reusing
    it
```
