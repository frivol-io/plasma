# How Plasma optimizes queries

:::{note}
Status: the optimizer exists, but you cannot run a query with it yet.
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

- Filters move through subqueries, joins, sorts, `UNION ALL`, `INTERSECT` and `EXCEPT`. A filter in `HAVING` on a
  `GROUP BY` column runs before the grouping.
- `FROM a, b WHERE a.id = b.id` runs as a join on `a.id = b.id`.
- A filter on the result of a [window function](../sql/window-functions.md) runs after it. One on a `PARTITION BY` column
  runs before it.
- A filter does not move past a `LIMIT`, or to the optional side of an outer join. That would change the
  result.

## Joins run in a good order

If Plasma knows how many rows the tables have, it chooses the order of inner joins itself. It joins the
tables that leave few rows first, and keeps the smaller side of a join in memory. For `FROM part, supplier, lineitem`
it starts with `lineitem` and one of the others if nothing links `part` and `supplier`.

- The sizes come from the statistics in Parquet files. CSV files have none. If they are missing for one of the
  tables, Plasma joins in the order you write. Then put each table after one it has an equality with.
- Outer, semi and anti joins stay where you put them. So do joins with a condition that can fail, such
  as `ON 1 / a.n = b.n`.
- Without `ORDER BY`, rows can come in another order than with other statistics. A `LIMIT` without `ORDER BY` can
  then pick other rows, and a sum of `double precision` values can differ in its last digits.

A join without an equality, such as a `CROSS JOIN` or `ON a.x < b.x`, works but compares
every row of one table with every row of the other, which is slow for large tables.

## Only the columns you use are read

A query on a table with 100 columns that uses three of them reads three. This also works through joins, `GROUP
BY` and subqueries, so a `SELECT *` in a subquery costs nothing extra. `count(*)` on a table reads no columns.

## Data in Parquet files is skipped

A Parquet file is split into row groups, and usually stores the smallest and largest value of each column in them.
With `WHERE day = DATE '2024-03-01'`, Plasma does not read the row groups in which no row can have that day.
Page indexes and Bloom filters are used too, if the file has them.

This works for conditions that compare a column with a fixed value: `=`, `<>`, `<`, `<=`, `>`, `>=`, `BETWEEN`, `IN` and
`IS NULL`, also combined with `AND`, `OR` and `NOT`. To skip more:

- Sort the file by the column you filter on most. In a file without any order, each row group has values from the
  whole range, so nothing can be skipped.
- Compare the column itself. `day >= DATE '2024-01-01'` skips data, `EXTRACT(year FROM day) >= 2024` does not. `LIKE`
  does not either.
- Put conditions that can fail, such as `10 / n > 1`, last. Only the conditions before them are used.

In the row groups it reads, Plasma decodes the columns of such conditions first, and the other columns only for
the rows that meet them. A condition that keeps few rows therefore saves most of the work even when the file has no
order.

## Some aggregates come from the footer

`SELECT count(*), count(x), min(x), max(x) FROM t` on a Parquet file, without `GROUP BY`, reads no page: the
footer has the answer. This works when every row group says its bounds of the column are exact, and with a `WHERE`
that the statistics decide for every row, such as `x > 0` on a column whose lowest value is 5. Float columns that
may hold NaN, and anything else in the query, are read as usual.

## Constants are computed once

`price > 10 * 2` becomes `price > 20`. Conditions that are always true disappear. If a condition can never be
true, its input is not read at all.

## Errors

An error such as division by zero can depend on which rows are computed. A condition that can
fail, such as `1 / n > 0`, does not move ahead of the filters and joins below it, so it does not see rows they
remove. A column that nobody uses is not computed, so an error in it does not appear.
