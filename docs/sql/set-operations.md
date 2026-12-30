# Set operations

```text
query {UNION | INTERSECT | EXCEPT} [ALL | DISTINCT] query
[ORDER BY column [, ...]]
[LIMIT {count | ALL}]
[OFFSET start]
```

A `query` is a [`SELECT`](select.md), [`VALUES`](select.md#values-and-table), or any query in
parentheses.

| Operation | Rows |
|---|---|
| `UNION` | Rows that are in either query, each once |
| `UNION ALL` | All rows of both queries |
| `INTERSECT` | Rows that are in both queries, each once |
| `INTERSECT ALL` | A row that is `m` times in the first query and `n` times in the second: `min(m, n)` times |
| `EXCEPT` | Rows of the first query that are not in the second, each once |
| `EXCEPT ALL` | The same row: `max(m - n, 0)` times |

`DISTINCT` is what you get without `ALL`.

```{doctest}
>>> import plasma as pm
>>> pm.sql("""
...     SELECT x
...     FROM (VALUES (1), (2)) AS t(x)
...     UNION
...     SELECT x
...     FROM (VALUES (2), (3)) AS u(x)
...     ORDER BY 1
... """).to_arrow().to_pydict()
{'x': [1, 2, 3]}
>>> pm.sql("""
...     SELECT x
...     FROM (VALUES (1), (1)) AS t(x)
...     UNION ALL
...     SELECT x
...     FROM (VALUES (1)) AS u(x)
...     ORDER BY 1
... """).to_arrow().to_pydict()
{'x': [1, 1, 1]}
>>> pm.sql("""
...     SELECT x
...     FROM (VALUES (1), (2), (2)) AS t(x)
...     INTERSECT ALL
...     SELECT x
...     FROM (VALUES (2), (2), (3)) AS u(x)
...     ORDER BY 1
... """).to_arrow().to_pydict()
{'x': [2, 2]}
>>> pm.sql("""
...     SELECT x
...     FROM (VALUES (1), (1), (2)) AS t(x)
...     EXCEPT ALL
...     SELECT x
...     FROM (VALUES (1)) AS u(x)
...     ORDER BY 1
... """).to_arrow().to_pydict()
{'x': [1, 2]}
```

Rows are equal if `GROUP BY` would put them in one group. So nulls are equal to each other, and so
are `NaN` and `NaN`, and `0.0` and `-0.0`. If equal rows look different, any of them can be the one
that is returned.

## Columns

Both queries need the same number of columns, and columns match by position. The result takes the
names of the first query. If the types in a column differ, both sides are cast to their
[common type](data-types.md#common-type). A `NULL` or a quoted string without a type takes the type
of the other side.

```{doctest}
>>> pm.sql("""
...     SELECT CAST(x AS text) AS x
...     FROM (SELECT 1 AS x UNION SELECT 2.5) AS u
...     ORDER BY 1
... """).to_arrow().to_pydict()
{'x': ['1.0', '2.5']}
>>> pm.sql("""
...     SELECT pg_typeof(x) AS t
...     FROM (SELECT 1 AS x UNION SELECT 2.5) AS u
... """).to_arrow().to_pydict()
{'t': ['decimal(11, 1)', 'decimal(11, 1)']}
>>> pm.sql("""
...     SELECT NULL AS x
...     UNION
...     SELECT 1
...     ORDER BY 1
... """).to_arrow().to_pydict()
{'x': [1, None]}
```

## Order of operations

`INTERSECT` binds tighter than `UNION` and `EXCEPT`. Otherwise operations group from the left.
Parentheses change that:

| Query | Groups as |
|---|---|
| `a UNION b INTERSECT c` | `a UNION (b INTERSECT c)` |
| `a EXCEPT b EXCEPT c` | `(a EXCEPT b) EXCEPT c` |

```{doctest}
>>> pm.sql("""
...     SELECT x
...     FROM (VALUES (1), (2)) AS t(x)
...     UNION
...     SELECT x
...     FROM (VALUES (2)) AS u(x)
...     INTERSECT
...     SELECT x
...     FROM (VALUES (2)) AS v(x)
...     ORDER BY 1
... """).to_arrow().to_pydict()
{'x': [1, 2]}
```

Parentheses can nest 50 levels deep, and [subqueries](subqueries.md) count too. A chain without
them can be any length.

## ORDER BY and LIMIT

After the last query, `ORDER BY`, `LIMIT` and `OFFSET` apply to the whole result. `ORDER BY` can
then only use the name or position of a column of the result, not an expression. Put a query in
parentheses to give it clauses of its own:

```{doctest}
>>> pm.sql("""
...     (SELECT x FROM (VALUES (3), (1)) AS t(x))
...     UNION ALL
...     (SELECT x FROM (VALUES (2)) AS u(x))
...     ORDER BY 1
...     LIMIT 2
... """).to_arrow().to_pydict()
{'x': [1, 2]}
>>> pm.sql("""
...     SELECT x
...     FROM (VALUES (1)) AS t(x)
...     UNION
...     SELECT 2
...     ORDER BY x + 1
... """)
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: after UNION, INTERSECT or
    EXCEPT, ORDER BY can only use the name or position of a column
    of the result; add this to every SELECT and sort by its position
```

If the parentheses hold the whole query, clauses may follow them too, but not if there is a `LIMIT`
or `OFFSET` inside, or an `ORDER BY` in both places. PostgreSQL accepts some of these, such as
`(SELECT a FROM t LIMIT 3) ORDER BY a`, and sorts before it applies the limit.

## Differences from PostgreSQL

- `ORDER BY` after a set operation takes only column names and positions, not expressions.
  PostgreSQL allows expressions over the result columns.
