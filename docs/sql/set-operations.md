# Set operations

:::{note}
Status: Plasma parses, checks and plans the set operations described here but cannot run them yet.
:::

```text
query {UNION | INTERSECT | EXCEPT} [ALL | DISTINCT] query
[ORDER BY column [, ...]]
[LIMIT {count | ALL}]
[OFFSET start]
```

A `query` is a [`SELECT`](select.md), [`VALUES`](select.md#values-and-table), or any query in parentheses.

| Operation | Rows |
|---|---|
| `UNION` | Rows that are in either query, each once |
| `UNION ALL` | All rows of both queries |
| `INTERSECT` | Rows that are in both queries, each once |
| `INTERSECT ALL` | A row that is `m` times in the first query and `n` times in the second: `min(m, n)` times |
| `EXCEPT` | Rows of the first query that are not in the second, each once |
| `EXCEPT ALL` | The same row: `max(m - n, 0)` times |

`DISTINCT` is what you get without `ALL`.

```sql
SELECT o_custkey FROM orders
EXCEPT
SELECT c_custkey FROM customer WHERE c_acctbal > 0
ORDER BY o_custkey
LIMIT 10;
```

Rows are equal if `GROUP BY` would put them in one group. So nulls are equal to each other, and so are `NaN`
and `NaN`, and `0.0` and `-0.0`. If equal rows look different, any of them can be the one that is returned.

## Columns

Both queries need the same number of columns, and columns match by position. The result takes the names of
the first query. If the types in a column differ, both sides are cast to their
[common type](data-types.md#common-type). A `NULL` or a quoted string without a type takes the type of the
other side.

## Order of operations

`INTERSECT` binds tighter than `UNION` and `EXCEPT`. Otherwise operations group from the left. Parentheses
change that:

| Query | Groups as |
|---|---|
| `a UNION b INTERSECT c` | `a UNION (b INTERSECT c)` |
| `a EXCEPT b EXCEPT c` | `(a EXCEPT b) EXCEPT c` |

Parentheses can nest 50 levels deep, and [subqueries](subqueries.md) count too. A chain without them can be any
length.

## ORDER BY and LIMIT

After the last query, `ORDER BY`, `LIMIT` and `OFFSET` apply to the whole result. `ORDER BY` can then only use
the name or position of a column of the result, not an expression. Put a query in parentheses to give it
clauses of its own:

```sql
(SELECT a FROM t ORDER BY a LIMIT 3)
UNION ALL
(SELECT b FROM u ORDER BY b LIMIT 3)
ORDER BY 1;
```

If the parentheses hold the whole query, clauses may follow them too, but not if there is a `LIMIT` or
`OFFSET` inside, or an `ORDER BY` in both places. PostgreSQL accepts some of these, such as
`(SELECT a FROM t LIMIT 3) ORDER BY a`, and sorts before it applies the limit.
