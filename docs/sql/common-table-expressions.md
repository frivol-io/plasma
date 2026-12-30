# Common table expressions

`WITH name [(column, ...)] AS (query), ...` before a query defines a named subquery that the query
can use like a table. It can refer to the ones defined before it, and with `WITH RECURSIVE` to
[itself](#recursive-queries).

Use it to make a query easier to read, not faster: Plasma runs the subquery again for each reference, where
PostgreSQL runs it once. If there is more than one reference, Plasma sorts the rows by all columns, so
that each reference sees the same rows.

```{doctest}
>>> import plasma as pm
>>> import pyarrow as pa
>>> items = pa.table({"kind": ["a", "b", "a"], "price": [10, 5, 7]})
>>> pm.sql("""
...     WITH big AS (SELECT kind, price FROM items WHERE price > 6)
...     SELECT kind, sum(price) AS total
...     FROM big
...     GROUP BY kind
...     ORDER BY kind
... """).to_arrow().to_pydict()
{'kind': ['a'], 'total': [17]}
```

The list can name fewer columns than the query has; the others keep their names. Later entries can
read earlier ones:

```{doctest}
>>> pm.sql("""
...     WITH t(a, b) AS (
...         SELECT 1, 'x'
...     ), u AS (SELECT a + 1 AS c, b FROM t)
...     SELECT c, b
...     FROM u
... """).to_arrow().to_pydict()
{'c': [2], 'b': ['x']}
```

A `WITH` list works anywhere a query does: in front of a `SELECT`, a `VALUES`, a set operation, a
subquery in `FROM`, and inside a [recursive](#recursive-queries) step.

(recursive-queries)=
## Recursive queries

`WITH RECURSIVE` lets a query read itself. A query in the list that reads itself has the form
*first* `UNION [ALL]` *step*:

```{doctest}
>>> staff = pa.table(
...     {
...         "id": [1, 2, 3, 4],
...         "name": ["Ada", "Bo", "Cy", "Di"],
...         "boss": [None, 1, 1, 2],
...     }
... )
>>> pm.sql("""
...     WITH RECURSIVE below(id, name, level) AS (
...         SELECT id, name, 0
...         FROM staff
...         WHERE boss IS NULL
...         UNION ALL
...         SELECT s.id, s.name, b.level + 1
...         FROM staff AS s
...         JOIN below AS b ON s.boss = b.id
...     )
...     SELECT name, level
...     FROM below
...     ORDER BY level, name
... """).to_arrow().to_pydict()
{'name': ['Ada', 'Bo', 'Cy', 'Di'], 'level': [0, 1, 1, 2]}
```

*first* runs once. Then *step* runs in rounds. In *step*, the name of the query stands for the rows
that the round before returned, not for all rows so far. The query ends after a round without rows.
With `UNION`, a round only keeps rows that are not in the result yet, and nulls are equal. So a
query that follows the edges of a graph also ends if the graph has cycles:

```{doctest}
>>> pm.sql("""
...     WITH RECURSIVE t(n) AS (
...         SELECT 1
...         UNION
...         SELECT n + 1
...         FROM t
...         WHERE n < 5
...     )
...     SELECT n
...     FROM t
...     ORDER BY n
... """).to_arrow().to_pydict()
{'n': [1, 2, 3, 4, 5]}
```

The rules for *step* are those of PostgreSQL:

- It reads the query once, in `FROM`. To use the rows of the last round twice, read them in a `WITH`
  list inside *step*, and use that twice:
  `UNION ALL (WITH last AS (SELECT n FROM t) SELECT ... FROM last a JOIN last b ...)`.
- It cannot read the query in a subquery in an expression, on the optional side of an outer join,
  on the right side of `EXCEPT`, in `EXCEPT ALL` or in `INTERSECT ALL`.
- The `SELECT` that reads the query cannot use aggregate functions.
- `ORDER BY`, `LIMIT` and `OFFSET` cannot follow *step*, unless it is in parentheses.
- *first* decides the types of the columns. If *step* needs a wider type, cast the column in
  *first*.

A `LIMIT` in the query that reads the recursive one stops it once there are enough rows, so this
ends:

```{doctest}
>>> pm.sql("""
...     WITH RECURSIVE t(n) AS (
...         SELECT 1
...         UNION ALL
...         SELECT n + 1
...         FROM t
...     )
...     SELECT n
...     FROM t
...     LIMIT 5
... """).to_arrow().to_pydict()
{'n': [1, 2, 3, 4, 5]}
```

This only works if nothing but a select list is between them. With a `WHERE`, `ORDER BY`, join or
aggregate the recursive query has to end by itself. Any other query without an end stops with an
error:

- after 1,000,000 rounds, or
- when the rows and what a round holds need more memory than the
  [limit](../user-guide/memory.md). Without a limit, recursive queries get 1 GiB.

Add a condition to *step*, such as `WHERE n < 100`. If the query does end but needs more memory,
set `PLASMA_MEMORY_LIMIT`.

`SEARCH BREADTH FIRST BY column, ... SET name` after the query orders the rounds breadth-first and
adds a column `name` of type `bigint` that numbers the rows from 1 in that order, so `ORDER BY name`
returns them as the rounds found them, each round ordered by the search columns:

```{doctest}
>>> pm.sql("""
...     WITH RECURSIVE t(n) AS (
...         SELECT 1
...         UNION ALL
...         SELECT n + 1
...         FROM t
...         WHERE n < 4
...     ) SEARCH BREADTH FIRST BY n SET seq
...     SELECT n, seq
...     FROM t
...     ORDER BY seq
... """).to_arrow().to_pydict()
{'n': [1, 2, 3, 4], 'seq': [1, 2, 3, 4]}
```

PostgreSQL gives the search column a composite value `(round, column, ...)` instead of a number;
ordering by it gives the same rows in the same order. `SEARCH DEPTH FIRST` and `CYCLE` are not
supported yet. The search columns must be columns of the query, the search column needs a new name,
and `SEARCH` needs a query that reads itself.

## Differences from PostgreSQL

- A common table expression that is referenced more than once is sorted by all its columns so that
  every reference sees the same rows; PostgreSQL runs it once and shares the result.
- A `LIMIT` on the query that reads a recursive one stops the recursion only when nothing but a
  select list is between them. PostgreSQL also stops it through a `WHERE` or a join.
