# Joins

```text
table [INNER] JOIN table condition
table {LEFT | RIGHT | FULL} [OUTER] JOIN table condition
table NATURAL [INNER | {LEFT | RIGHT | FULL} [OUTER]] JOIN table
table CROSS JOIN table
table, table
```

where `condition` is one of:

```text
ON expression
USING (column [, ...]) [AS alias]
```

| Join | Rows |
|---|---|
| `INNER` | Pairs of rows that meet the condition. `JOIN` alone means this |
| `LEFT` | The inner join, plus each left row without a match, with nulls for the right columns |
| `RIGHT` | The inner join, plus each right row without a match, with nulls for the left columns |
| `FULL` | The inner join, plus the unmatched rows of both sides |
| `CROSS`, or a comma | Every pair of rows |

```{doctest}
>>> import plasma as pm
>>> import pyarrow as pa
>>> orders = pa.table(
...     {
...         "o_orderkey": [1, 2, 3],
...         "o_custkey": [1, 2, 1],
...         "o_totalprice": [100.0, 50.0, 25.0],
...     }
... )
>>> customer = pa.table(
...     {"c_custkey": [1, 2, 9], "c_name": ["Ann", "Bob", "Cid"]}
... )
>>> pm.sql("""
... SELECT o.o_orderkey, c.c_name
... FROM orders AS o JOIN customer AS c ON o.o_custkey = c.c_custkey
... ORDER BY o.o_orderkey
... """).to_arrow().to_pydict()
{'o_orderkey': [1, 2, 3], 'c_name': ['Ann', 'Bob', 'Ann']}
```

## Conditions

`INNER`, `LEFT`, `RIGHT` and `FULL` joins need `ON` or `USING`. `CROSS` and `NATURAL` joins take
neither.

`USING (a, b)` means that `a` and `b` are equal on both sides, and each appears once in the result.
`AS alias` names the pair of joined columns, so that `alias.a` refers to them. `NATURAL` is `USING`
with every column name that both sides share.

```{doctest}
>>> pm.sql("""
...     SELECT *
...     FROM (VALUES (1, 'a')) AS a(id, x)
...     JOIN (VALUES (1, 'b')) AS b(id, y) USING (id)
... """).to_arrow().to_pydict()
{'id': [1], 'x': ['a'], 'y': ['b']}
>>> pm.sql("""
...     SELECT *
...     FROM (VALUES (1, 'a')) AS a(id, x)
...     NATURAL JOIN (VALUES (1, 'b')) AS b(id, y)
... """).to_arrow().to_pydict()
{'id': [1], 'x': ['a'], 'y': ['b']}
```

## Outer joins

```{doctest}
>>> pm.sql("""
...     SELECT c.c_name, o.o_orderkey
...     FROM customer AS c
...     LEFT JOIN orders AS o ON o.o_custkey = c.c_custkey
...     ORDER BY c.c_name, o.o_orderkey NULLS LAST
... """).to_arrow().to_pydict()
{'c_name': ['Ann', 'Ann', 'Bob', 'Cid'],
 'o_orderkey': [1, 3, 2, None]}
>>> pm.sql("""
...     SELECT o.o_orderkey, c.c_name
...     FROM orders AS o
...     RIGHT JOIN customer AS c ON o.o_custkey = c.c_custkey
...     ORDER BY o.o_orderkey NULLS LAST, c.c_name
... """).to_arrow().to_pydict()
{'o_orderkey': [1, 2, 3, None],
 'c_name': ['Ann', 'Bob', 'Ann', 'Cid']}
>>> pm.sql("""
...     SELECT o.o_orderkey, c.c_name
...     FROM orders AS o
...     FULL JOIN customer AS c ON o.o_custkey = c.c_custkey
...     ORDER BY o.o_orderkey NULLS LAST, c.c_name
... """).to_arrow().to_pydict()
{'o_orderkey': [1, 2, 3, None],
 'c_name': ['Ann', 'Bob', 'Ann', 'Cid']}
```

## CROSS JOIN and commas

```{doctest}
>>> pm.sql("""
...     SELECT a.x, b.y
...     FROM (
...         VALUES (1), (2)
...     ) AS a(x), (VALUES ('p'), ('q')) AS b(y)
...     ORDER BY 1, 2
... """).to_arrow().to_pydict()
{'x': [1, 1, 2, 2], 'y': ['p', 'q', 'p', 'q']}
```

## Grouping

Joins group from the left: `a JOIN b ON x JOIN c ON y` is `(a JOIN b ON x) JOIN c ON y`.
Parentheses change that, and an alias after them names the joined result:

```sql
SELECT *
FROM a
LEFT JOIN (b JOIN c USING (id)) AS bc ON a.id = bc.id;
```

Each condition belongs to the nearest join before it that has none, so `a JOIN b JOIN c ON x ON y`
is `a JOIN (b JOIN c ON x) ON y`.

A comma groups last: `a, b JOIN c ON x` is `a CROSS JOIN (b JOIN c ON x)`, so `x` cannot use the
columns of `a`.

Parentheses must hold a join: `FROM (a)` is an error, and so is `FROM (a, b)`.

Joins can nest 250 levels deep, counting parentheses and joins that still wait for their
condition. A chain that groups from the left can be any length. The tables of one `FROM` can have
200,000 columns together, and `USING` or `NATURAL FULL JOIN` can merge one column of at most 100
tables.

## LATERAL

`JOIN LATERAL (query) s ON ...` and `LEFT JOIN LATERAL ...` work: the subquery reads the columns of
the left side, as in PostgreSQL. A `LATERAL` subquery cannot be the right side of a `RIGHT` or
`FULL JOIN`.

```{doctest}
>>> items = pa.table({"kind": ["a", "b", "a"], "price": [10, 5, 7]})
>>> pm.sql("""
... SELECT i.kind, s.doubled
... FROM items AS i, LATERAL (SELECT i.price * 2 AS doubled) AS s
... ORDER BY 1, 2
... """).to_arrow().to_pydict()
{'kind': ['a', 'a', 'b'], 'doubled': [14, 20, 10]}
```

Table functions other than `generate_series` give an error that names the feature.

## Differences from PostgreSQL

- `JOIN LATERAL` is spelled the same, but a `LATERAL` subquery cannot be the right side of a
  `RIGHT` or `FULL JOIN`.
- A `LATERAL` subquery in a comma list (`FROM a, LATERAL (...) s`) works as well.
