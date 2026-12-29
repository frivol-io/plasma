# SELECT

:::{note}
Status: Plasma parses, checks and plans the statements described here but cannot run them yet.
:::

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
`FETCH {FIRST | NEXT} [count] {ROW | ROWS} ONLY` is the standard spelling of `LIMIT count`; without a
count it means one row.

```sql
SELECT l_returnflag, sum(l_quantity) AS quantity
FROM tpch.lineitem AS l
WHERE l_shipdate <= DATE '1998-12-01' - INTERVAL '90' DAY
GROUP BY l_returnflag
HAVING count(*) > 10
ORDER BY quantity DESC NULLS LAST
LIMIT 5;
```

Plasma takes one statement at a time. Semicolons before and after it are ignored; a second statement
or an empty text is an error.

## FROM

A source is a table, a [subquery](subqueries.md), a [join](joins.md) or `generate_series(start, stop [, step])`,
which returns the integers from `start` to `stop` by `step`, 1 if left out. A subquery can be `LATERAL`,
which lets it read the columns of the sources to its left: `FROM a, LATERAL (SELECT ... WHERE b.id = a.id) s`. Its one column is named
`generate_series`. Write a table as `name`, `schema.name` or `catalog.schema.name`, with an optional alias:
`lineitem AS l` or `lineitem l`. An alias can also rename the columns: `lineitem AS l (order_key, part_key)`.

## Select list

An item is an expression, `*`, or `*` with a table name, such as `l.*`. Name an expression with
`AS label`. Any keyword can be a label after `AS`. `AS` can be left out, except before some keywords
such as `YEAR`; the error message says when it is needed.

The select list and `ORDER BY` can have 200,000 columns together, counting each column that `*` returns.

A column without a label gets the name PostgreSQL gives it: the name of the column or function, the
type of a cast, `case`, or `?column?`. A cast and a `CASE` take the name of the column or function inside
them if there is one; for `CASE` that is the `ELSE` value. A quoted string or `NULL` without a type is
returned as `text`.

## DISTINCT and DISTINCT ON

`SELECT DISTINCT` returns each row once. `SELECT DISTINCT ON (expr, ...)` returns the first row of each
group of equal `expr` values, where "first" is decided by `ORDER BY` as in PostgreSQL: without `ORDER BY`
the choice is arbitrary, and `ORDER BY` items need not be in the select list. `DISTINCT ON` cannot be
combined with `GROUP BY`, `HAVING`, grouping sets or aggregate functions; group in a subquery in `FROM`
instead. Unlike `DISTINCT`, the `DISTINCT ON` expressions need not be in the select list.

```sql
SELECT DISTINCT ON (kind) name, price FROM items ORDER BY kind, price DESC;
```

## GROUP BY and HAVING

A query with `GROUP BY`, `HAVING` or an aggregate returns one row for each group. Without `GROUP BY` the
whole input is one group, so there is exactly one row, also when the input is empty.

An item of `GROUP BY` is one of these:

- an expression over the columns of `FROM`
- the position of a column in the select list, such as `1`
- a label from the select list, alone. If `FROM` has a column with that name, the column is used.
- `ALL`, which groups by every select item that is not an aggregate or window call, as in PostgreSQL;
  `DISTINCT` after `BY` is accepted and changes nothing, because every item already groups once

Outside aggregates, the select list, `HAVING` and `ORDER BY` can use only grouped expressions, on their own or
inside bigger ones:

```sql
SELECT (x + 1) * 2 FROM t GROUP BY x + 1;  -- fine
SELECT x FROM t GROUP BY x + 1;            -- error: x has more than one value in a group
```

Plasma tables have no primary keys, so grouping by a key does not make the other columns of that table
available, as it does in PostgreSQL. Add them to `GROUP BY`.

### Grouping sets: ROLLUP, CUBE, GROUPING SETS

`GROUP BY ROLLUP(a, b)`, `CUBE(a, b)` and `GROUPING SETS ((a), (b), ())` aggregate over several sets of
grouping expressions at once, as if the query were the `UNION ALL` of one query per set. A column that the
current set does not group by is NULL in its rows. `ROLLUP(a, b)` is `GROUPING SETS ((a, b), (a), ())`,
`CUBE(a, b)` is every subset of `{a, b}`, and a parenthesized list such as `(a, b)` groups as one element.

```sql
SELECT n % 3, sum(q) FROM items GROUP BY ROLLUP(n % 3) ORDER BY 1;
```

`GROUPING(a, b)` returns the bitmask of the arguments that the current set does not have; the leftmost
argument is the highest bit. It is only allowed with `ROLLUP`, `CUBE` or `GROUPING SETS`.

## ORDER BY

An item is a position, a label or an expression. A label must stand alone and wins over a column of the same
name, the opposite of `GROUP BY`. An expression need not be in the select list, except with
`SELECT DISTINCT`.

Nulls sort as if they were larger than every value: last for `ASC`, first for `DESC`. `NULLS FIRST` and
`NULLS LAST` change that.

## LIMIT and OFFSET

Both take a whole number from 0, written out. `NULL` means no limit, or no offset. `FETCH FIRST n ROWS ONLY`
is the same as `LIMIT n`. `FETCH FIRST n ROWS WITH TIES` also returns the rows that are tied with the last
returned one in every `ORDER BY` key, so it needs `ORDER BY`.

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
| `$1` | Parameter |
| `x IS [NOT] NULL`, `TRUE`, `FALSE`, `UNKNOWN` | `x ISNULL` and `x NOTNULL` mean the same as the `NULL` forms |
| `x IS [NOT] DISTINCT FROM y` | Comparison that treats nulls as equal |
| `x [NOT] BETWEEN [SYMMETRIC] low AND high` | `SYMMETRIC` swaps the bounds if they are the wrong way round |
| `x [NOT] IN (a, b)` | |
| `(s, e) [NOT] OVERLAPS (s2, e2)` | true when the ranges overlap; four values, `(s, e, s2, e2)`, mean two ranges |
| `(a, b) = (c, d)`, `(a, b) IN ((c, d), ...)`, `(a, b) BETWEEN (c, d) AND (e, f)` | row values: `=`/`<>` compare item by item, `<` `<=` `>` `>=` and `BETWEEN` compare lexicographically, `IN` matches any row |
| `x [NOT] LIKE pattern [ESCAPE c]` | `ILIKE` is the same, ignoring letter case |
| `CASE WHEN condition THEN a ELSE b END` | |
| `CASE x WHEN value THEN a ELSE b END` | |
| `CAST(x AS type)`, `x::type` | |
| `f(a, b)`, `count(*)`, `count(DISTINCT a)` | |
| `sum(a) FILTER (WHERE condition)` | |
| `rank() OVER (PARTITION BY a ORDER BY b)` | [Window function](window-functions.md) |

Put parentheses around a lower bound of `BETWEEN` that uses `AND`, `OR`, `NOT`, `IN`, `LIKE` or
`IS NULL`.

Expressions can nest 250 levels deep. Each pair of parentheses, function call or right-hand operand is a
level. A chain such as `a + b + c + ...` or `a OR b OR ...` does not count, so it can be any length.

## Set operations

`UNION`, `INTERSECT` and `EXCEPT` combine queries. See [set operations](set-operations.md).

## Common table expressions

`WITH name [(column, ...)] AS (query), ...` before a query defines a named subquery that the query can
use like a table. Each reference inlines the query, so use it for clarity, not to avoid work. A common table
expression that is used more than once is sorted by all its columns, so every reference sees the same rows,
whatever order the query produced them in; PostgreSQL instead runs such a query once.
A common table expression can refer to the ones defined before it. With `WITH RECURSIVE` it can also refer to
later ones, and to [itself](#recursive-queries). The list can name fewer columns than the query has; the others keep
their names.

```sql
WITH big AS (SELECT a, b FROM t WHERE a > 1), pair(a, b) AS (SELECT big.a, big.b FROM big JOIN u ON big.a = u.id)
SELECT a FROM pair ORDER BY a LIMIT 10
```

(recursive-queries)=
### Recursive queries

A query in a `WITH RECURSIVE` list that reads itself has the form *first* `UNION [ALL]` *step*:

```sql
WITH RECURSIVE below(id, name, level) AS (
    SELECT id, name, 0 FROM staff WHERE boss IS NULL
    UNION ALL
    SELECT staff.id, staff.name, below.level + 1 FROM staff JOIN below ON staff.boss = below.id
)
SELECT name, level FROM below ORDER BY level, name
```

*first* runs once. Then *step* runs in rounds. In *step*, the name of the query stands for the rows that the round
before returned, not for all rows so far. The query ends after a round without rows. With `UNION`, a round only keeps
rows that are not in the result yet, and nulls are equal. So a query that follows the edges of a graph also ends
if the graph has cycles.

The rules for *step* are those of PostgreSQL:

- It reads the query once, in `FROM`. To use the rows of the last round twice, read them in a `WITH` list inside
  *step*, and use that twice: `UNION ALL (WITH last AS (SELECT n FROM t) SELECT ... FROM last a JOIN last b ...)`.
- It cannot read the query in a subquery in an expression, on the optional side of an outer join, on the right side of
  `EXCEPT`, in `EXCEPT ALL` or in `INTERSECT ALL`.
- The `SELECT` that reads the query cannot use aggregate functions.
- `ORDER BY`, `LIMIT` and `OFFSET` cannot follow *step*, unless it is in parentheses.
- *first* decides the types of the columns. If *step* needs a wider type, cast the column in *first*.

A `LIMIT` in the query that reads the recursive one stops it once there are enough rows, so this ends:

```sql
WITH RECURSIVE t(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM t) SELECT n FROM t LIMIT 5
```

This only works if nothing but a select list is between them. With a `WHERE`, `ORDER BY`, join or aggregate the recursive
query has to end by itself. Any other query without an end stops with an error:

- after 1,000,000 rounds, or
- when the rows and what a round holds need more memory than the [limit](../user-guide/memory.md). Without a limit,
  recursive queries get 1 GiB.

Add a condition to *step*, such as `WHERE n < 100`. If the query does end but needs more memory, set
`PLASMA_MEMORY_LIMIT`.

`SEARCH BREADTH FIRST BY column, ... SET name` after the query orders the rounds breadth-first and adds a column
`name` of type `bigint` that numbers the rows from 1 in that order, so `ORDER BY name` returns them as the rounds
found them, each round ordered by the search columns:

```sql
WITH RECURSIVE below(id, name, level) AS (
    SELECT id, name, 0 FROM staff WHERE boss IS NULL
    UNION ALL
    SELECT staff.id, staff.name, below.level + 1 FROM staff JOIN below ON staff.boss = below.id
) SEARCH BREADTH FIRST BY id SET seq
SELECT id, name, seq FROM below ORDER BY seq
```

PostgreSQL gives the search column a composite value `(round, column, ...)` instead of a number; ordering by it
gives the same rows in the same order. `SEARCH DEPTH FIRST` and `CYCLE` are not supported yet. The search columns
must be columns of the query, the search column needs a new name, and `SEARCH` needs a query that reads itself.

## VALUES and TABLE

`VALUES (row), ...` is a query that returns the given rows, with columns named `column1`, `column2` and so on:

```sql
VALUES (1, 'a'), (2, 'b')
```

A `VALUES` query in `FROM` can be given an alias and column names:

```sql
SELECT a, b FROM (VALUES (1, 'x'), (2, 'y')) AS t(a, b)
```

`TABLE name` is `SELECT * FROM name`. Both work anywhere a query does, including set operations and subqueries
in `FROM`.

## Not supported yet


These give an error that names the feature: some [subqueries](subqueries.md#not-supported-yet); recursive queries that
use columns of an outer query or refer to each other; `SEARCH` and `CYCLE`; arrays and field selection; `COLLATE`; `AT TIME ZONE`;
A `ORDER BY` inside a call; `WITHIN GROUP`; named arguments;
`CURRENT_DATE` and similar words.

## Differences from PostgreSQL

- The select list cannot be empty.
- `t.*` must be a whole item in the select list, without a label. The one exception is `count(t.*)`,
  which counts rows like `count(*)`, as in PostgreSQL.
- `LIMIT` and `OFFSET` take constant calculations, such as `LIMIT 5 + 5`, and round fractions to the
  nearest integer, halves to even, as PostgreSQL does. Columns and subqueries are not allowed there.
- A `LIMIT` stops a [recursive query](#recursive-queries) only from directly above it. PostgreSQL also stops it through a
  `WHERE` or a join.
- The size or precision of a type must be a whole number, not an expression.
- The type of a constant such as `DATE '2024-01-31'` can have a size only if it is a built-in type, as
  in `NUMERIC(10, 2) '1.5'`.
