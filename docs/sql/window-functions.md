# Window functions

:::{note}
Status: Plasma parses, checks and plans the window functions described here but cannot run them yet.
:::

A window function computes a value for each row from other rows, without combining them into one:

```sql
SELECT o_custkey, o_orderkey, o_totalprice,
       rank() OVER (PARTITION BY o_custkey ORDER BY o_totalprice DESC) AS place,
       sum(o_totalprice) OVER (PARTITION BY o_custkey ORDER BY o_orderkey) AS spent_so_far
FROM orders;
```

```text
function(arguments) [FILTER (WHERE condition)] OVER {name | (window)}

window:  [name] [PARTITION BY expression [, ...]]
         [ORDER BY expression [ASC | DESC] [NULLS {FIRST | LAST}] [, ...]] [frame]
frame:   {ROWS | RANGE | GROUPS} {start | BETWEEN start AND end} [EXCLUDE excluded]
start, end: UNBOUNDED PRECEDING | offset PRECEDING | CURRENT ROW | offset FOLLOWING | UNBOUNDED FOLLOWING
excluded:   CURRENT ROW | GROUP | TIES | NO OTHERS
```

`PARTITION BY` splits the rows into partitions. A function only sees the partition of its row. Without it all rows
are one partition. `ORDER BY` orders the rows in each partition for the function; it does not order the result
of the query. Nulls sort as in [`ORDER BY` of a query](select.md#order-by).

## Functions

| Function | Result |
|---|---|
| `row_number()` | the position of the row in its partition, from 1 |
| `rank()` | 1 plus the number of rows before the first tie of this row |
| `dense_rank()` | as `rank`, but without gaps after ties |
| `percent_rank()` | `(rank - 1) / (rows in the partition - 1)`, or 0 if the partition has one row |
| `cume_dist()` | the share of the partition's rows up to and including this row's ties |
| `ntile(n)` | the number of the row's part if the partition is cut into `n` parts of about equal size. The first parts get the extra rows |
| `lag(x [, offset [, default]])` | `x` of the row `offset` rows before this one, 1 if left out. `default` if there is no such row |
| `lead(x [, offset [, default]])` | the same for the row after this one |
| `first_value(x)` | `x` of the first row in the frame |
| `last_value(x)` | `x` of the last row in the frame |
| `nth_value(x, n)` | `x` of row `n` in the frame, from 1 |

`row_number`, `rank` and `dense_rank` return `bigint`, `percent_rank` and `cume_dist` return `double precision`,
`ntile` returns `integer`, and the others the type of `x`.
`offset` and `n` are `integer`. `x` and `default` are converted to their [common type](data-types.md#common-type).

Every [aggregate function](functions.md#aggregate-functions) also works with `OVER`, with the same types and nulls. It
uses the rows in the frame, and `FILTER` uses only those that meet the condition.

Rows that `ORDER BY` does not tell apart are *ties*. Their order is not fixed, so `row_number`, `lag` and frames in
`ROWS` can differ between runs with ties. Add a unique column to `ORDER BY` to prevent that.

## Frames

The frame is the part of the partition that aggregates, `first_value`, `last_value` and `nth_value` use. The other
functions ignore it. The unit decides how bounds count:

| Unit | `offset PRECEDING` starts at | `CURRENT ROW` is |
|---|---|---|
| `ROWS` | the row `offset` rows before this one | only this row |
| `GROUPS` | the first row of the group of ties `offset` groups before this one | this row and its ties |
| `RANGE` | the first row whose `ORDER BY` value is at most `offset` before the value of this row | this row and its ties |

A frame with only a start ends at `CURRENT ROW`. **Without a frame it is `RANGE UNBOUNDED PRECEDING`**: from the start of
the partition to the last tie of the row, or the whole partition if there is no `ORDER BY`. So
`last_value(x) OVER (ORDER BY y)` is not the last value of the partition. For that, write
`ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING`.

`EXCLUDE` leaves rows out of the frame: the row itself (`CURRENT ROW`), the row and its ties (`GROUP`), or only
its ties (`TIES`).

- An offset is a constant from 0. A calculation such as `2 + 1` works, a column does not.
- `GROUPS` needs `ORDER BY`. `RANGE` with an offset needs exactly one `ORDER BY` expression.
- `RANGE` with an offset works for numbers, dates, times, timestamps and intervals. For the last four the
  offset is an interval: `ORDER BY o_orderdate RANGE INTERVAL '7' DAY PRECEDING`.
- With `RANGE` the frame of a row with a null in `ORDER BY` has the other nulls, and what `UNBOUNDED` adds.
- A frame can be empty. Then `count` is 0 and the others are null.

## Named windows

`WINDOW name AS (window) [, ...]` after `HAVING` names windows, so that several calls can use one. A window can
start from an earlier one and add an order or a frame:

```sql
SELECT o_orderkey, rank() OVER newest, count(*) OVER (newest ROWS 6 PRECEDING)
FROM orders
WINDOW customer AS (PARTITION BY o_custkey), newest AS (customer ORDER BY o_orderdate DESC);
```

It cannot add a `PARTITION BY`, a second `ORDER BY`, or anything to a window that has a frame.

## Where they can be used

Window functions can be in the select list and in `ORDER BY`. They run after `WHERE`, `GROUP BY` and `HAVING`, and before
`DISTINCT` and `LIMIT`. In a query with `GROUP BY` they see one row per group, and can contain aggregates:
`rank() OVER (ORDER BY sum(x) DESC)`.

To filter on the result, use a subquery:

```sql
SELECT o_custkey, o_orderkey
FROM (SELECT o_custkey, o_orderkey, row_number() OVER (PARTITION BY o_custkey ORDER BY o_orderdate DESC) AS n FROM orders) AS t
WHERE n = 1;
```

`lag`, `lead`, `first_value`, `last_value` and `nth_value` take `IGNORE NULLS` or `RESPECT NULLS`
between the call and `OVER`, as in PostgreSQL: `lag(x, 1) IGNORE NULLS OVER (ORDER BY y)` skips null
values when it steps; the default is `RESPECT NULLS`.

## Not supported yet

These give an error:

- aggregates that Plasma does not have, such as `stddev`
- `DISTINCT` in a call, such as `count(DISTINCT x) OVER ()`. PostgreSQL does not have it either
- a subquery as the offset of a frame
- a window function in a query with `GROUPING SETS`, `ROLLUP` or `CUBE`. Group in a subquery in `FROM` instead
- intervals of months and years as the offset of `RANGE`

## Differences from PostgreSQL

- The types of `sum` and `avg` [differ](functions.md#differences-from-postgresql). A `sum` of integers is an error only if the
  result for some row does not fit in 64 bits.
- In a text without a type, as in `RANGE '7 days' PRECEDING`, PostgreSQL finds an interval. Plasma needs
  `INTERVAL '7' DAY`.
