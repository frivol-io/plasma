# Subqueries

A subquery is a `SELECT` in parentheses inside another statement. It can have every clause that
[SELECT](select.md) describes, and [set operations](set-operations.md). Subqueries can nest 50
levels deep; other parentheses around a query count too.

## In FROM

A subquery in `FROM` works like a table. It needs a name, and an alias can rename its columns:

```{doctest}
>>> import plasma as pm
>>> import pyarrow as pa
>>> items = pa.table({"kind": ["a", "b", "a"], "price": [10, 5, 7]})
>>> pm.sql("""
...     SELECT kind, n
...     FROM (
...         SELECT kind, count(*) AS n
...         FROM items
...         GROUP BY kind
...     ) AS per_kind
...     ORDER BY kind
... """).to_arrow().to_pydict()
{'kind': ['a', 'b'], 'n': [2, 1]}
```

It cannot use the columns of the tables next to it; write `LATERAL` before it to allow that (see
[joins](joins.md#lateral)).

## As a value

A subquery that returns one column can stand wherever an expression can. Without a row its value
is null. More than one row is an error:

```{doctest}
>>> orders = pa.table(
...     {
...         "o_orderkey": [1, 2, 3],
...         "o_custkey": [1, 2, 1],
...         "o_totalprice": [100.0, 50.0, 25.0],
...     }
... )
>>> customer = pa.table(
...     {"c_custkey": [1, 2], "c_name": ["Ann", "Bob"]}
... )
>>> pm.sql("""
...     SELECT c.c_name, (
...         SELECT max(o.o_totalprice)
...         FROM orders AS o
...         WHERE o.o_custkey = c.c_custkey
...     ) AS biggest
...     FROM customer AS c
...     ORDER BY c.c_name
... """).to_arrow().to_pydict()
{'c_name': ['Ann', 'Bob'], 'biggest': [100.0, 50.0]}
```

## EXISTS, IN, ANY and ALL

| Condition | True when |
|---|---|
| `EXISTS (query)` | the query returns a row. Its select list is not computed |
| `x IN (query)` | `x` is equal to one of the values |
| `(a, b) IN (query)` | the row equals one of the rows; the query must return the same number of columns |
| `x = ANY (query)` | the same; also with `<>`, `<`, `<=`, `>` and `>=`. `SOME` is another word for `ANY` |
| `x > ALL (query)` | the comparison is true for every value, or there are none |

```{doctest}
>>> pm.sql("""
...     SELECT c.c_name
...     FROM customer AS c
...     WHERE EXISTS (
...         SELECT 1
...         FROM orders AS o
...         WHERE o.o_custkey = c.c_custkey
...     )
...     ORDER BY 1
... """).to_arrow().to_pydict()
{'c_name': ['Ann', 'Bob']}
>>> pm.sql("""
...     SELECT x
...     FROM (VALUES (1), (2), (3)) AS t(x)
...     WHERE x IN (SELECT o_custkey FROM orders)
...     ORDER BY 1
... """).to_arrow().to_pydict()
{'x': [1, 2]}
>>> pm.sql("""
...     SELECT x
...     FROM (VALUES (1), (2), (3)) AS t(x)
...     WHERE x > ALL (
...         SELECT o_custkey
...         FROM orders
...     ) OR x > ANY (SELECT o_custkey FROM orders)
...     ORDER BY 1
... """).to_arrow().to_pydict()
{'x': [2, 3]}
>>> pm.sql("""
...     SELECT (1, 2) IN (
...         SELECT x, y
...         FROM (VALUES (1, 2), (3, 4)) AS u(x, y)
...     ) AS v
... """).to_arrow().to_pydict()
{'v': [True]}
```

`IN`, `ANY` and `ALL` need a query with one column. A null on either side makes a comparison
unknown:

- `x IN (1, 2, null)` is null if `x` is 3, so `x NOT IN (...)` is never true once the query returns
  a null. Use `NOT EXISTS`, or leave the nulls out with `WHERE y IS NOT NULL`.
- If the query returns no rows, `IN` and `ANY` are false and `ALL` is true, even if `x` is null.

In `(a, b) IN (query)`, a null only matters if the other values of the row are equal: `(1, null)` is
not in a query that returns `(2, 5)`, but it may be in one that returns `(1, 5)`.

`LIKE ANY` and `LIKE ALL` compare a text with each pattern that the query returns. `ILIKE` ignores
letter case, and `NOT LIKE` works too:

```{doctest}
>>> pm.sql("""
...     SELECT 'apple' LIKE ANY (
...         SELECT pattern FROM (VALUES ('a%'), ('b%')) AS p(pattern)
...     ) AS v
... """).to_arrow().to_pydict()
{'v': [True]}
```

## Columns of the outer query

A subquery in an expression can use the columns of the queries around it. A name is looked up in
the subquery's own tables first, then in the query around it, and so on. The example above reads
`c.c_custkey` inside the subquery.

A misspelled column can therefore mean a column of the outer query without an error. Write the
table name in front of columns to prevent this.

In a query with `GROUP BY` or aggregates, a subquery in the select list, `HAVING` or `ORDER BY`
can only use the columns that are grouped.

## How they run

Plasma turns subqueries into joins, so a subquery does not run again for each row:

- `EXISTS`, `IN` and `= ANY` in `WHERE`, directly or joined with `AND`, are the fastest. So is
  `NOT EXISTS`.
- `NOT IN` is as fast only if neither side can be null.
- Equalities between the subquery and the outer query allow a hash join. Without one, every pair
  of rows is compared. `x < (SELECT max(y) FROM t)` is then much faster than
  `x < ANY (SELECT y FROM t)`.

An error in a subquery that uses no columns of the outer query, such as division by zero, is
reported even if no row needs its value.

## Not supported yet

- A subquery in the `ON` condition of a `LEFT`, `RIGHT` or `FULL JOIN`, or in `ORDER BY` after a
  [set operation](set-operations.md#order-by-and-limit)
- `LIMIT` and `OFFSET` in a subquery that uses columns of the outer query, and `FULL JOIN` of the
  rows that depend on them
- An aggregate in a subquery that only uses columns of the outer query, such as
  `(SELECT max(o.x) FROM t)`
- comparing several columns at once with `ANY` and `ALL`
- An aggregate on the left of `IN`, `ANY` or `ALL` in the select list, such as `count(*) IN (query)`. It works in `HAVING`
- Some subqueries need the rows of the outer query twice. They give an error if its tables come
  from a subquery with `LIMIT`, with a sum or average of `real` or `double precision`, or with a
  window function such as `row_number` whose result depends on the order of ties

## Differences from PostgreSQL

- A subquery that returns too many rows is an error in more cases, because PostgreSQL skips some
  that cannot change the result.
- A subquery in `FROM` needs a name, as in the SQL standard. PostgreSQL has not required one since
  version 16.
