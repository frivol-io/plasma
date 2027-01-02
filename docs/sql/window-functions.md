# Window functions

A window function computes a value for each row from other rows, without combining them into one:

```{doctest}
>>> import plasma as pm
>>> import pyarrow as pa
>>> orders = pa.table(
...     {
...         "o_orderkey": [1, 2, 3],
...         "o_custkey": [1, 1, 2],
...         "o_totalprice": [100.0, 50.0, 25.0],
...     }
... )
>>> pm.sql("""
...     SELECT
...         o_orderkey,
...         o_totalprice,
...         rank() OVER (PARTITION BY o_custkey
...             ORDER BY o_totalprice DESC) AS place,
...         sum(o_totalprice)
...             OVER (PARTITION BY o_custkey ORDER BY o_orderkey)
...                 AS spent_so_far
...     FROM orders
...     ORDER BY o_orderkey
... """).to_arrow().to_pydict()
{'o_orderkey': [1, 2, 3],
 'o_totalprice': [100.0, 50.0, 25.0],
 'place': [1, 2, 1],
 'spent_so_far': [100.0, 150.0, 25.0]}
```

```text
function(arguments) [FILTER (WHERE condition)] OVER {name | (window)}

window:
    [name]
    [PARTITION BY expression [, ...]]
    [ORDER BY expression [ASC | DESC] [NULLS {FIRST | LAST}] [, ...]]
    [frame]
frame:
    {ROWS | RANGE | GROUPS} {start | BETWEEN start AND end}
    [EXCLUDE excluded]
start, end:
    UNBOUNDED PRECEDING | offset PRECEDING | CURRENT ROW |
    offset FOLLOWING | UNBOUNDED FOLLOWING
excluded:
      CURRENT ROW | GROUP | TIES | NO OTHERS
```

`PARTITION BY` splits the rows into partitions. A function only sees the partition of its row.
Without it all rows are one partition. `ORDER BY` orders the rows in each partition for the
function; it does not order the result of the query. Nulls sort as in
[`ORDER BY` of a query](select.md#order-by).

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

`row_number`, `rank` and `dense_rank` return `bigint`, `percent_rank` and `cume_dist` return
`double precision`, `ntile` returns `integer`, and the others the type of `x`. `offset` and `n` are
`integer`. `x` and `default` are converted to their [common type](data-types.md#common-type).

```{doctest}
>>> pm.sql("""
...     SELECT
...         x, row_number() OVER (ORDER BY x) AS rn,
...         rank() OVER (ORDER BY x) AS r,
...         dense_rank() OVER (ORDER BY x) AS dr
...     FROM (VALUES (1), (2), (2), (3)) AS t(x)
...     ORDER BY x
... """).to_arrow().to_pydict()
{'x': [1, 2, 2, 3], 'rn': [1, 2, 3, 4], 'r': [1, 2, 2, 4],
 'dr': [1, 2, 2, 3]}
>>> pm.sql("""
...     SELECT
...         x, percent_rank() OVER (ORDER BY x) AS pr,
...         cume_dist() OVER (ORDER BY x) AS cd,
...         ntile(2) OVER (ORDER BY x) AS nt
...     FROM (VALUES (1), (2), (3), (4)) AS t(x)
...     ORDER BY x
... """).to_arrow().to_pydict()
{'x': [1, 2, 3, 4],
 'pr': [0.0, 0.3333333333333333, 0.6666666666666666, 1.0],
 'cd': [0.25, 0.5, 0.75, 1.0],
 'nt': [1, 1, 2, 2]}
>>> pm.sql("""
...     SELECT
...         x, lag(x) OVER (ORDER BY x) AS prev,
...         lead(x, 1, 0) OVER (ORDER BY x) AS next
...     FROM (VALUES (1), (2), (3)) AS t(x)
...     ORDER BY x
... """).to_arrow().to_pydict()
{'x': [1, 2, 3], 'prev': [None, 1, 2], 'next': [2, 3, 0]}
>>> pm.sql("""
...     SELECT
...         x,
...         first_value(x) OVER (ORDER BY x) AS f,
...         last_value(x)
...             OVER (ORDER BY x ROWS BETWEEN UNBOUNDED PRECEDING
...             AND UNBOUNDED FOLLOWING) AS l,
...         nth_value(x, 2)
...             OVER (ORDER BY x ROWS BETWEEN UNBOUNDED PRECEDING
...             AND UNBOUNDED FOLLOWING) AS n
...     FROM (VALUES (1), (2), (3)) AS t(x)
...     ORDER BY x
... """).to_arrow().to_pydict()
{'x': [1, 2, 3], 'f': [1, 1, 1], 'l': [3, 3, 3], 'n': [2, 2, 2]}
```

Every [aggregate function](functions.md#aggregate-functions) also works with `OVER`, with the same types
and nulls. It uses the rows in the frame. `mode`, `entropy` and `mad` need a window without `ORDER BY`.

```{doctest}
>>> pm.sql("""
...     SELECT
...         x, kind,
...         sum(x) OVER (PARTITION BY kind ORDER BY x) AS running
...     FROM (VALUES (1, 'a'), (2, 'a'), (10, 'b')) AS t(x, kind)
...     ORDER BY kind, x
... """).to_arrow().to_pydict()
{'x': [1, 2, 10], 'kind': ['a', 'a', 'b'], 'running': [1, 3, 10]}
```

`string_agg` joins the texts in the order of the window. `median` takes little more time for a long frame than for a
short one:

```{doctest}
>>> pm.sql("""
...     SELECT
...         x,
...         median(x) OVER (ORDER BY x ROWS 2 PRECEDING) AS mid,
...         string_agg(name, '+') OVER (ORDER BY x) AS names
...     FROM (VALUES (1, 'a'), (2, 'b'), (10, 'c'), (20, 'd'))
...         AS t(x, name)
...     ORDER BY x
... """).to_arrow().to_pydict()
{'x': [1, 2, 10, 20],
 'mid': [1.0, 1.5, 2.0, 10.0],
 'names': ['a', 'a+b', 'a+b+c', 'a+b+c+d']}
```

With `DISTINCT`, an aggregate uses each value of the frame once. The frame has to start at the first row of the
partition, as it does without a frame, and `corr` and the covariances don't take `DISTINCT`:

```{doctest}
>>> pm.sql("""
...     SELECT
...         day,
...         count(DISTINCT visitor) OVER (ORDER BY day) AS so_far,
...         count(DISTINCT visitor) OVER () AS total
...     FROM (VALUES (1, 'ann'), (2, 'bo'), (3, 'ann'), (4, 'cy'))
...         AS visits(day, visitor)
...     ORDER BY day
... """).to_arrow().to_pydict()
{'day': [1, 2, 3, 4], 'so_far': [1, 2, 2, 3], 'total': [3, 3, 3, 3]}
```

Rows that `ORDER BY` does not tell apart are *ties*. Their order is not fixed, so `row_number`,
`lag` and frames in `ROWS` can differ between runs with ties. Add a unique column to `ORDER BY` to
prevent that.

## Frames

The frame is the part of the partition that aggregates, `first_value`, `last_value` and
`nth_value` use. The other functions ignore it. The unit decides how bounds count:

| Unit | `offset PRECEDING` starts at | `CURRENT ROW` is |
|---|---|---|
| `ROWS` | the row `offset` rows before this one | only this row |
| `GROUPS` | the first row of the group of ties `offset` groups before this one | this row and its ties |
| `RANGE` | the first row whose `ORDER BY` value is at most `offset` before the value of this row | this row and its ties |

A frame with only a start ends at `CURRENT ROW`.

**Without a frame it is `RANGE UNBOUNDED PRECEDING`**: from the start of the partition to the current row and
the rows that sort equal to it. Without `ORDER BY` it is the whole partition.

So `last_value(x) OVER (ORDER BY y)` is not the last value of the partition. For that, write
`ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING`.

`EXCLUDE` leaves rows out of the frame: the row itself (`CURRENT ROW`), the row and its ties
(`GROUP`), or only its ties (`TIES`).

```{doctest}
>>> pm.sql("""
...     SELECT
...         x,
...         sum(x) OVER (ORDER BY x ROWS BETWEEN 1 PRECEDING
...             AND CURRENT ROW) AS s,
...         count(*) OVER (ORDER BY x GROUPS BETWEEN 1 PRECEDING
...             AND 1 FOLLOWING) AS c
...     FROM (VALUES (1), (2), (2), (3)) AS t(x)
...     ORDER BY x
... """).to_arrow().to_pydict()
{'x': [1, 2, 2, 3], 's': [1, 3, 4, 5], 'c': [3, 4, 4, 3]}
```

- An offset is a constant from 0. A calculation such as `2 + 1` works, a column does not.
- `GROUPS` needs `ORDER BY`. `RANGE` with an offset needs exactly one `ORDER BY` expression.
- `RANGE` with an offset works for numbers, dates, times, timestamps and intervals. For the last
  four the offset is an interval: `ORDER BY o_orderdate RANGE INTERVAL '7' DAY PRECEDING`.
- With `RANGE` the frame of a row with a null in `ORDER BY` has the other nulls, and what
  `UNBOUNDED` adds.
- A frame can be empty. Then `count` is 0 and the others are null.

## Named windows

`WINDOW name AS (window) [, ...]` after `HAVING` names windows, so that several calls can use one.
A window can start from an earlier one and add an order or a frame:

```{doctest}
>>> pm.sql("""
...     SELECT x, rank() OVER w
...     FROM (VALUES (2), (1), (3)) AS t(x)
...     WINDOW w AS (ORDER BY x)
...     ORDER BY x
... """).to_arrow().to_pydict()
{'x': [1, 2, 3], 'rank': [1, 2, 3]}
```

It cannot add a `PARTITION BY`, a second `ORDER BY`, or anything to a window that has a frame.

## Where they can be used

Window functions can be in the select list and in `ORDER BY`. They run after `WHERE`, `GROUP BY`
and `HAVING`, and before `DISTINCT` and `LIMIT`. In a query with `GROUP BY` they see one row per
group, and can contain aggregates: `rank() OVER (ORDER BY sum(x) DESC)`.

To filter on the result, use a subquery:

```sql
SELECT o_custkey, o_orderkey
FROM (
    SELECT
        o_custkey,
        o_orderkey,
        row_number()
            OVER (PARTITION BY o_custkey ORDER BY o_orderdate DESC)
                AS n
    FROM orders
) AS t
WHERE n = 1;
```

`lag`, `lead`, `first_value`, `last_value` and `nth_value` take `IGNORE NULLS` or `RESPECT NULLS`
between the call and `OVER`, as in PostgreSQL: `lag(x, 1) IGNORE NULLS OVER (ORDER BY y)` skips
null values when it steps; the default is `RESPECT NULLS`.

```{doctest}
>>> pm.sql("""
...     SELECT x, lag(x) IGNORE NULLS OVER (ORDER BY x) AS v
...     FROM (VALUES (1), (NULL), (3)) AS t(x)
...     ORDER BY x
... """).to_arrow().to_pydict()
{'x': [1, 3, None], 'v': [None, 1, 3]}
```

## Not supported yet

These give an error:

- `mode` with `OVER` and an `ORDER BY` or a smaller frame
- `string_agg` with an `ORDER BY` inside the call and `OVER`. Put the order in the window instead
- `DISTINCT` in a call with a frame that does not start at the first row of the partition, or with `EXCLUDE`
- a subquery as the offset of a frame
- a window function in a query with `GROUPING SETS`, `ROLLUP` or `CUBE`. Group in a subquery in
  `FROM` instead
- intervals of months and years as the offset of `RANGE`
- `FILTER (WHERE ...)` after `OVER`

## Differences from PostgreSQL

- The types of `sum` and `avg` [differ](functions.md#differences-from-postgresql). A `sum` of
  integers is an error only if the result for some row does not fit in 64 bits.
- In a text without a type, as in `RANGE '7 days' PRECEDING`, PostgreSQL finds an interval. Plasma
  needs `INTERVAL '7' DAY`.
- `percentile_cont` and `percentile_disc` also work with `OVER`. In PostgreSQL they don't.
- PostgreSQL does not have `DISTINCT` in a call with `OVER`.
