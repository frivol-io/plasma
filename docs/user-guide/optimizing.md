# How Plasma optimizes queries

:::{note}
Status: the optimizer exists, but you cannot run a query with it yet. The Parquet reader does not skip
row groups yet either.
:::

Plasma rewrites a query before it runs. The result stays the same, but fewer rows and columns are read. You do
not have to turn anything on. The [plan of a query](inspecting-queries.md) shows what changed.

## Filters run early

Plasma moves each part of a `WHERE` to the earliest place where it gives the same result:

```sql
SELECT c.name, o.total
FROM customers c JOIN orders o ON o.customer_id = c.id
WHERE o.total > 100 AND c.country = 'NL'
```

Both tables are filtered before the join, so the join has fewer rows to match.

- Filters move through subqueries, joins, sorts and `UNION ALL`. A filter in `HAVING` on a `GROUP BY` column runs
  before the grouping.
- `FROM a, b WHERE a.id = b.id` runs as a join on `a.id = b.id`.
- A filter does not move past a `LIMIT`, or to the optional side of an outer join. That would change the
  result.

Plasma joins tables in the order you write them. When you list tables with commas, put each table after one it
has an equality with. A join without an equality, such as a `CROSS JOIN` or `ON a.x < b.x`, works but compares
every row of one table with every row of the other, which is slow for large tables.

## Only the columns you use are read

A query on a table with 100 columns that uses three of them reads three. This also works through joins, `GROUP
BY` and subqueries, so a `SELECT *` in a subquery costs nothing extra. `count(*)` on a table reads no columns.

## Constants are computed once

`price > 10 * 2` becomes `price > 20`. Conditions that are always true disappear. If a condition can never be
true, its input is not read at all.

## Errors

An error such as division by zero can depend on which rows are computed. A condition that can
fail, such as `1 / n > 0`, does not move ahead of the filters and joins below it, so it does not see rows they
remove. A column that nobody uses is not computed, so an error in it does not appear.
