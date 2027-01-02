# SELECT

```text
SELECT [ALL | DISTINCT] item [, ...]
[FROM source [, ...]]
[WHERE condition]
[GROUP BY expression [, ...]]
[HAVING condition]
[WINDOW name AS (window) [, ...]]
[ORDER BY expression [ASC | DESC] [NULLS {FIRST | LAST}] [, ...]]
[LIMIT {count | ALL}]
[OFFSET start [ROW | ROWS]]
```

Clauses must come in this order, except that `OFFSET` may come before `LIMIT`. Each can appear once.
`FETCH {FIRST | NEXT} [count] {ROW | ROWS} ONLY` is the standard spelling of `LIMIT count`; without
a count it means one row. `FETCH ... WITH TIES` also returns the rows tied with the last one.

```{doctest}
>>> import plasma as pm
>>> import pyarrow as pa
>>> items = pa.table({"kind": ["a", "b", "a"], "price": [10, 5, 7]})
>>> pm.sql("""
... SELECT kind, sum(price) AS total, count(*) AS n
... FROM items
... WHERE price > 4
... GROUP BY kind
... HAVING count(*) >= 1
... ORDER BY total DESC
... LIMIT 10
... """).to_arrow().to_pydict()
{'kind': ['a', 'b'], 'total': [17, 5], 'n': [2, 1]}
```

Plasma takes one statement at a time; see [statements](statements.md).

## FROM

A source is one of these:

- a table: `name`, `schema.name` or `catalog.schema.name`
- a [subquery](subqueries.md). With `LATERAL` it can read the columns of the sources to its left:
  `FROM a, LATERAL (SELECT ... WHERE b.id = a.id) s`
- a [join](joins.md)
- [`generate_series(start, stop [, step])`](#generate_series), a list of integers, dates or times

Each source can have an alias, `lineitem AS l` or `lineitem l`, which can also rename the columns:
`lineitem AS l (order_key, part_key)`.

```{doctest}
>>> pm.sql("""
... SELECT i.kind, s.doubled
... FROM items AS i, LATERAL (SELECT i.price * 2 AS doubled) AS s
... ORDER BY 1, 2
... """).to_arrow().to_pydict()
{'kind': ['a', 'a', 'b'], 'doubled': [14, 20, 10]}
```

### generate_series

`generate_series(start, stop [, step])` makes a table with one column, named `generate_series`. It counts from
`start` to `stop`, and includes `stop` if a step ends there. Without a step it counts by 1:

```{doctest}
>>> pm.sql("""
...     SELECT generate_series
...     FROM generate_series(1, 5)
... """).to_arrow().to_pydict()
{'generate_series': [1, 2, 3, 4, 5]}
>>> pm.sql("""
...     SELECT n
...     FROM generate_series(10, 2, -3) AS t(n)
... """).to_arrow().to_pydict()
{'n': [10, 7, 4]}
```

With dates or timestamps, the step is an interval and the result is a `timestamp`. To make a calendar, cast it to
`date`:

```{doctest}
>>> pm.sql("""
...     SELECT CAST(CAST(t.day AS date) AS text) AS day,
...            dayname(t.day) AS name
...     FROM generate_series(
...         DATE '2024-02-28', DATE '2024-03-01', INTERVAL '1 day'
...     ) AS t(day)
... """).to_arrow().to_pydict()
{'day': ['2024-02-28', '2024-02-29', '2024-03-01'],
 'name': ['Wednesday', 'Thursday', 'Friday']}
```

- The arguments must be constant. Integers and the step are written as numbers and an interval. A date can also be
  calculated, as in `current_date - 30`.
- A step cannot be a number of months, because an [interval](data-types.md) has no months. Make every day, and keep the
  first of each month: `WHERE day(t.day) = 1`.
- It is a source in `FROM`, not a function for the select list: `SELECT generate_series(1, 3)` is an error.

## Select list

An item is an expression, `*`, or `*` with a table name, such as `l.*`. Name an expression with
`AS label`. Any keyword can be a label after `AS`. `AS` can be left out, except before some keywords
such as `YEAR`; the error message says when it is needed.

```{doctest}
>>> pm.sql("""
...     SELECT *
...     FROM items
...     ORDER BY price
... """).to_arrow().to_pydict()
{'kind': ['b', 'a', 'a'], 'price': [5, 7, 10]}
>>> pm.sql("""
...     SELECT i.*
...     FROM items AS i
...     ORDER BY i.price
... """).to_arrow().to_pydict()
{'kind': ['b', 'a', 'a'], 'price': [5, 7, 10]}
>>> pm.sql("""
...     SELECT count(t.*)
...     FROM items AS t
... """).to_arrow().to_pydict()
{'count': [3]}
```

The select list and `ORDER BY` can have 200,000 columns together, counting each column that `*`
returns.

A column without a label gets the name PostgreSQL gives it: the name of the column or function,
the type of a cast, `case`, or `?column?`. A cast and a `CASE` take the name of the column or
function inside them if there is one; for `CASE` that is the `ELSE` value. A quoted string or
`NULL` without a type is returned as `text`.

## WHERE

```{doctest}
>>> pm.sql("""
...     SELECT kind, price
...     FROM items
...     WHERE price > 6
...     ORDER BY price
... """).to_arrow().to_pydict()
{'kind': ['a', 'a'], 'price': [7, 10]}
```

## DISTINCT and DISTINCT ON

`SELECT DISTINCT` returns each row once.

`SELECT DISTINCT ON (expr, ...)` returns one row for each value of `expr`: the first one in the order of
`ORDER BY`. Without `ORDER BY` you can get any of them. The expressions in `DISTINCT ON` and `ORDER BY` do not
have to be in the select list.

You cannot combine `DISTINCT ON` with `GROUP BY`, `HAVING`, grouping sets or aggregate functions. Group in a
subquery in `FROM` instead.

```{doctest}
>>> pm.sql("""
...     SELECT DISTINCT kind
...     FROM items
...     ORDER BY kind
... """).to_arrow().to_pydict()
{'kind': ['a', 'b']}
>>> pm.sql("""
...     SELECT DISTINCT ON (kind) kind, price
...     FROM items
...     ORDER BY kind, price DESC
... """).to_arrow().to_pydict()
{'kind': ['a', 'b'], 'price': [10, 5]}
```

## GROUP BY and HAVING

A query with `GROUP BY`, `HAVING` or an aggregate returns one row for each group. Without
`GROUP BY` the whole input is one group, so there is exactly one row, also when the input is
empty.

```{doctest}
>>> pm.sql("""
...     SELECT kind, count(*) AS n, sum(price) AS total
...     FROM items
...     GROUP BY kind
...     ORDER BY kind
... """).to_arrow().to_pydict()
{'kind': ['a', 'b'], 'n': [2, 1], 'total': [17, 5]}
>>> pm.sql("""
...     SELECT count(*) AS n, sum(price) AS total
...     FROM items
...     WHERE price > 100
... """).to_arrow().to_pydict()
{'n': [0], 'total': [None]}
>>> pm.sql("""
...     SELECT kind, count(*) AS n
...     FROM items
...     GROUP BY kind
...     HAVING count(*) > 1
...     ORDER BY kind
... """).to_arrow().to_pydict()
{'kind': ['a'], 'n': [2]}
```

An item of `GROUP BY` is one of these:

- an expression over the columns of `FROM`
- the position of a column in the select list, such as `1`
- a label from the select list, alone. If `FROM` has a column with that name, the column is used.
- `ALL`, which groups by every select item that is not an aggregate or window call, as in
  PostgreSQL; `DISTINCT` after `BY` is accepted and changes nothing, because every item already
  groups once

```{doctest}
>>> pm.sql("""
...     SELECT price % 2 AS parity, count(*)
...     FROM items
...     GROUP BY price % 2
...     ORDER BY 1
... """).to_arrow().to_pydict()
{'parity': [0, 1], 'count': [1, 2]}
>>> pm.sql("""
...     SELECT kind, count(*)
...     FROM items
...     GROUP BY 1
...     ORDER BY 1
... """).to_arrow().to_pydict()
{'kind': ['a', 'b'], 'count': [2, 1]}
```

Outside aggregates, the select list, `HAVING` and `ORDER BY` can use only grouped expressions, on
their own or inside bigger ones:

```{doctest}
>>> pm.sql("""
...     SELECT (price + 1) * 2 AS doubled
...     FROM items
...     GROUP BY price + 1
...     ORDER BY 1
... """).to_arrow().to_pydict()
{'doubled': [12, 16, 22]}
>>> pm.sql("SELECT price FROM items GROUP BY kind")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: column items.price has more than one value
    in a group; add it to GROUP BY, or use an aggregate such as
    max(items.price); grouping by a key is not enough, because
    Plasma tables have no primary keys
```

Plasma tables have no primary keys, so grouping by a key does not make the other columns of that
table available, as it does in PostgreSQL. Add them to `GROUP BY`. `HAVING` cannot use a label of
the select list; write out what it stands for.

### Grouping sets: ROLLUP, CUBE, GROUPING SETS

To group in several ways in one query, use one of these:

- `GROUP BY GROUPING SETS ((a), (b), ())` groups by `a`, then by `b`, then takes all rows together
- `GROUP BY ROLLUP(a, b)` is short for `GROUPING SETS ((a, b), (a), ())`
- `GROUP BY CUBE(a, b)` is short for `GROUPING SETS ((a, b), (a), (b), ())`

The result is the `UNION ALL` of one query per set. A column is NULL in the rows of a set that does not group by
it. A list in parentheses, such as `(a, b)`, counts as one element.

```{doctest}
>>> pm.sql("""
...     SELECT kind, sum(price) AS total
...     FROM items
...     GROUP BY ROLLUP(kind)
...     ORDER BY 1 NULLS LAST
... """).to_arrow().to_pydict()
{'kind': ['a', 'b', None], 'total': [17, 5, 22]}
>>> pm.sql("""
...     SELECT kind, sum(price) AS total
...     FROM items
...     GROUP BY GROUPING SETS ((kind), ())
...     ORDER BY 1 NULLS LAST
... """).to_arrow().to_pydict()
{'kind': ['a', 'b', None], 'total': [17, 5, 22]}
```

`GROUPING(a, b)` returns the bitmask of the arguments that the current set does not have; the
leftmost argument is the highest bit. It is only allowed with `ROLLUP`, `CUBE` or
`GROUPING SETS`.

```{doctest}
>>> pm.sql("""
...     SELECT grouping(kind) AS g, count(*)
...     FROM items
...     GROUP BY ROLLUP(kind)
...     ORDER BY 1
... """).to_arrow().to_pydict()
{'g': [0, 0, 1], 'count': [2, 1, 3]}
```

## ORDER BY

An item is a position, a label or an expression. A label must stand alone and wins over a column
of the same name, the opposite of `GROUP BY`. An expression need not be in the select list, except
with `SELECT DISTINCT`.

```{doctest}
>>> pm.sql("""
...     SELECT kind
...     FROM items
...     ORDER BY price DESC
...     LIMIT 1
... """).to_arrow().to_pydict()
{'kind': ['a']}
>>> pm.sql("""
...     SELECT x
...     FROM (VALUES (1), (NULL), (2)) AS t(x)
...     ORDER BY x DESC NULLS LAST
... """).to_arrow().to_pydict()
{'x': [2, 1, None]}
```

Nulls sort as if they were larger than every value: last for `ASC`, first for `DESC`. `NULLS
FIRST` and `NULLS LAST` change that.

## LIMIT and OFFSET

Both take a whole number from 0, written out. `NULL` means no limit, or no offset.
`FETCH FIRST n ROWS ONLY` is the same as `LIMIT n`. `FETCH FIRST n ROWS WITH TIES` also returns the
rows that are tied with the last returned one in every `ORDER BY` key, so it needs `ORDER BY`.

```{doctest}
>>> pm.sql("""
...     SELECT x
...     FROM (VALUES (1), (2), (3), (4)) AS t(x)
...     ORDER BY x
...     LIMIT 2
...     OFFSET 1
... """).to_arrow().to_pydict()
{'x': [2, 3]}
>>> pm.sql("""
...     SELECT x
...     FROM (VALUES (1), (2), (3)) AS t(x)
...     ORDER BY x
...     FETCH FIRST 2 ROWS ONLY
... """).to_arrow().to_pydict()
{'x': [1, 2]}
>>> pm.sql("""
...     SELECT x
...     FROM (VALUES (1), (2), (2), (3)) AS t(x)
...     ORDER BY x
...     FETCH FIRST 2 ROWS WITH TIES
... """).to_arrow().to_pydict()
{'x': [1, 2, 2]}
>>> pm.sql("SELECT x FROM (VALUES (1)) AS t(x) LIMIT x")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: LIMIT must be a constant
    number, such as 10 or 2 * 5; columns and subqueries are not
    supported there
```

## Operator precedence

From tightest to loosest, as in
[PostgreSQL](https://www.postgresql.org/docs/current/sql-syntax-lexical.html#SQL-PRECEDENCE):

| Operators | Grouping |
|---|---|
| `.` | left |
| `::` | left |
| `+` `-` before a value | right |
| `^` | left |
| `*` `/` `%` | left |
| `+` `-` | left |
| any other operator, such as `\|\|` | left |
| `BETWEEN` `IN` `LIKE` `ILIKE` | none |
| `<` `>` `=` `<=` `>=` `<>` | none |
| `IS` `ISNULL` `NOTNULL` | none |
| `NOT` | right |
| `AND` | left |
| `OR` | left |

- `-2 ^ 2` is `(-2) ^ 2`, and `2 ^ 3 ^ 2` is `(2 ^ 3) ^ 2`.
- `a < b < c` is an error. Write `a < b AND b < c`.
- `NOT a = b` is `NOT (a = b)`.

## Expressions

| Form | Notes |
|---|---|
| `t.price`, `"Unit price"` | Column names; see [identifiers](lexical-structure.md#identifiers) |
| `42`, `1.5`, `'text'`, `TRUE`, `NULL` | [Constants](lexical-structure.md#string-constants) |
| `DATE '2024-01-31'`, `INTERVAL '90' DAY` | A type name and a string make a constant of that type |
| `INTERVAL '1 day 02:03:04'`, `INTERVAL '02:03:04.5'` | An interval string, as PostgreSQL reads it: quantities with units or a clock time; months and years are refused |
| `$1` | Parameter; not supported yet, see [statements](statements.md#parameters) |
| `x IS [NOT] NULL`, `TRUE`, `FALSE`, `UNKNOWN` | `x ISNULL` and `x NOTNULL` mean the same as the `NULL` forms |
| `x IS [NOT] DISTINCT FROM y` | Comparison that treats nulls as equal |
| `x [NOT] BETWEEN [SYMMETRIC] low AND high` | `SYMMETRIC` swaps the bounds if they are the wrong way round |
| `x [NOT] IN (a, b)` | |
| `(s, e) [NOT] OVERLAPS (s2, e2)` | true when the ranges overlap; four values, `(s, e, s2, e2)`, mean two ranges |
| `(a, b) = (c, d)`, `(a, b) IN ((c, d), ...)`, `(a, b) BETWEEN (c, d) AND (e, f)` | row values: `=`/`<>` compare item by item, `<` `<=` `>` `>=` and `BETWEEN` compare lexicographically, `IN` matches any row |
| `x [NOT] LIKE pattern [ESCAPE c]` | `ILIKE` is the same, ignoring letter case |
| `CASE WHEN condition THEN a ELSE b END` | |
| `CASE x WHEN value THEN a ELSE b END` | |
| `CAST(x AS type)`, `x::type` | see [CAST](cast.md) |
| `f(a, b)`, `count(*)`, `count(DISTINCT a)` | see [functions](functions.md) |
| `sum(a) FILTER (WHERE condition)` | uses only the rows that meet the condition; see [aggregates](functions.md#aggregate-functions) |
| `rank() OVER (PARTITION BY a ORDER BY b)` | [Window function](window-functions.md) |

```{doctest}
>>> pm.sql("""
...     SELECT
...         2 ^ 10 AS power, 7 / 2 AS quotient, 7 % 3 AS remainder,
...         'Post' || 'gre' || 'SQL' AS word
... """).to_arrow().to_pydict()
{'power': [1024.0], 'quotient': [3], 'remainder': [1],
 'word': ['PostgreSQL']}
>>> pm.sql("""
...     SELECT
...         2 BETWEEN 1 AND 3 AS a,
...         5 BETWEEN SYMMETRIC 3 AND 1 AS b, 2 IN (1, 2, 3) AS c,
...         3 IN (1, 2, NULL) AS d
... """).to_arrow().to_pydict()
{'a': [True], 'b': [False], 'c': [True], 'd': [None]}
>>> pm.sql("""
...     SELECT
...         NULL IS NULL AS a, 1 NOTNULL AS b,
...         NULL IS DISTINCT FROM NULL AS c,
...         1 IS NOT DISTINCT FROM 1 AS d
... """).to_arrow().to_pydict()
{'a': [True], 'b': [True], 'c': [False], 'd': [True]}
>>> pm.sql("""
...     SELECT
...         (1, 2) = (1, 2) AS a, (1, 2) < (1, 3) AS b,
...         (1, 2) IN ((1, 2), (3, 4)) AS c
... """).to_arrow().to_pydict()
{'a': [True], 'b': [True], 'c': [True]}
>>> pm.sql("""
...     SELECT (DATE '2024-01-01', DATE '2024-01-10')
...         OVERLAPS (DATE '2024-01-05', DATE '2024-01-20') AS v
... """).to_arrow().to_pydict()
{'v': [True]}
>>> pm.sql("""
...     SELECT
...         CAST('42' AS INTEGER) AS n,
...         42::text AS s,
...         CAST(DATE '2024-01-31' + INTERVAL '1' DAY AS text)
...             AS next_day
... """).to_arrow().to_pydict()
{'n': [42], 's': ['42'], 'next_day': ['2024-02-01 00:00:00']}
>>> pm.sql("""
...     SELECT CASE WHEN price > 6 THEN 'big' ELSE 'small' END
...         AS size
...     FROM items
...     ORDER BY price
... """).to_arrow().to_pydict()
{'size': ['small', 'big', 'big']}
```

Put parentheses around a lower bound of `BETWEEN` that uses `AND`, `OR`, `NOT`, `IN`, `LIKE` or
`IS NULL`.

Expressions can nest 250 levels deep. Each pair of parentheses, function call or right-hand
operand is a level. A chain such as `a + b + c + ...` or `a OR b OR ...` does not count, so it can be
any length.

## Set operations

`UNION`, `INTERSECT` and `EXCEPT` combine queries. See [set operations](set-operations.md).

## Common table expressions

`WITH name AS (query) ...` before a query defines named subqueries, including recursive ones. See
[common table expressions](common-table-expressions.md).

## VALUES and TABLE

`VALUES (row), ...` is a query that returns the given rows, with columns named `column1`,
`column2` and so on:

```{doctest}
>>> pm.sql("VALUES (1, 'a'), (2, 'b')").to_arrow().to_pydict()
{'column1': [1, 2], 'column2': ['a', 'b']}
```

A `VALUES` query in `FROM` can be given an alias and column names:

```{doctest}
>>> pm.sql("""
...     SELECT a, b
...     FROM (VALUES (1, 'x'), (2, 'y')) AS t(a, b)
...     ORDER BY a
... """).to_arrow().to_pydict()
{'a': [1, 2], 'b': ['x', 'y']}
```

`TABLE name` is `SELECT * FROM name`. Both work anywhere a query does, including set operations
and subqueries in `FROM`.

```{doctest}
>>> pm.sql("TABLE items ORDER BY price").to_arrow().to_pydict()
{'kind': ['b', 'a', 'a'], 'price': [5, 7, 10]}
```

## Not supported yet

These give an error that names the feature:

- some [subqueries](subqueries.md#not-supported-yet)
- recursive queries that use columns of an outer query or refer to each other
- `SEARCH DEPTH FIRST` and `CYCLE`
- arrays and field selection
- `COLLATE`, `AT LOCAL`, `CURRENT_TIME` and similar words
- an `ORDER BY` inside a call of anything but `string_agg`, `any_value`, `first` and `last`, `WITHIN GROUP` after anything but `percentile_cont`, `percentile_disc`, `mode` and `listagg`, and named arguments
- parameters such as `$1`

## Differences from PostgreSQL

- The select list cannot be empty.
- `t.*` must be a whole item in the select list, without a label. The one exception is `count(t.*)`,
  which counts rows like `count(*)`, as in PostgreSQL.
- `LIMIT` and `OFFSET` take constant calculations, such as `LIMIT 5 + 5`, and round fractions to the
  nearest integer, halves to even, as PostgreSQL does. Columns and subqueries are not allowed there.
- A `LIMIT` stops a [recursive query](common-table-expressions.md#recursive-queries) only from
  directly above it. PostgreSQL also stops it through a `WHERE` or a join.
- The size or precision of a type must be a whole number, not an expression.
- The type of a constant such as `DATE '2024-01-31'` can have a size only if it is a built-in type,
  as in `NUMERIC(10, 2) '1.5'`.
- `generate_series` is only a table source in `FROM`; PostgreSQL also allows it in the select list. For two dates,
  PostgreSQL returns `timestamp with time zone`.
