# Subqueries

:::{note}
Status: Plasma parses, checks and plans subqueries but cannot run SQL yet.
:::

A subquery is a `SELECT` in parentheses inside another statement. It can have every clause that
[SELECT](select.md) describes, and [set operations](set-operations.md). Subqueries can nest 50 levels deep; other
parentheses around a query count too.

## In FROM

A subquery in `FROM` works like a table. It needs a name, and an alias can rename its columns:

```sql
SELECT orders, count(*) AS customers
FROM (
    SELECT o_custkey, count(*)
    FROM orders
    GROUP BY o_custkey
) AS per_customer (customer, orders)
GROUP BY orders;
```

It cannot use the columns of the tables next to it. That needs `LATERAL`, which is not supported yet.

## As a value

A subquery that returns one column can stand wherever an expression can. Without a row its value is null. More
than one row is an error:

```sql
SELECT c_name, (SELECT max(o_orderdate) FROM orders WHERE o_custkey = c_custkey) AS last_order
FROM customer
WHERE c_acctbal > (SELECT avg(c_acctbal) FROM customer);
```

## EXISTS, IN, ANY and ALL

| Condition | True when |
|---|---|
| `EXISTS (query)` | the query returns a row. Its select list is not computed |
| `x IN (query)` | `x` is equal to one of the values |
| `(a, b) IN (query)` | the row equals one of the rows; the query must return the same number of columns |
| `x = ANY (query)` | the same; also with `<>`, `<`, `<=`, `>` and `>=`. `SOME` is another word for `ANY` |
| `x > ALL (query)` | the comparison is true for every value, or there are none |
| `x [NOT] [I]LIKE ANY (query)` | `x` matches one of the patterns, as with `OR`; `ALL` needs every pattern to match |

`IN`, `ANY` and `ALL` need a query with one column. A null on either side makes a comparison unknown:

- `x IN (1, 2, null)` is null if `x` is 3, so `x NOT IN (...)` is never true once the query returns a null. Use `NOT
  EXISTS`, or leave the nulls out with `WHERE y IS NOT NULL`.
- If the query returns no rows, `IN` and `ANY` are false and `ALL` is true, even if `x` is null.

## Columns of the outer query

A subquery in an expression can use the columns of the queries around it. A name is looked up in the subquery's
own tables first, then in the query around it, and so on:

```sql
SELECT o_orderpriority, count(*)
FROM orders
WHERE EXISTS (
    SELECT 1 FROM lineitem WHERE l_orderkey = o_orderkey AND l_commitdate < l_receiptdate
)
GROUP BY o_orderpriority;
```

A misspelled column can therefore mean a column of the outer query without an error. Write the table
name in front of columns to prevent this.

In a query with `GROUP BY` or aggregates, a subquery in the select list, `HAVING` or `ORDER BY` can only use the
columns that are grouped.

## How they run

Plasma turns subqueries into joins, so a subquery does not run again for each row:

- `EXISTS`, `IN` and `= ANY` in `WHERE`, directly or joined with `AND`, are the fastest. So is `NOT EXISTS`.
- `NOT IN` is as fast only if neither side can be null.
- Equalities between the subquery and the outer query allow a hash join. Without one, every pair of rows is
  compared. `x < (SELECT max(y) FROM t)` is then much faster than `x < ANY (SELECT y FROM t)`.

An error in a subquery that uses no columns of the outer query, such as division by zero, is reported even if
no row needs its value.

## Not supported yet

- A subquery in the `ON` condition of a `LEFT`, `RIGHT` or `FULL JOIN`, or in `ORDER BY` after a
  [set operation](set-operations.md#order-by-and-limit)
- `LIMIT` and `OFFSET` in a subquery that uses columns of the outer query, and `FULL JOIN` of the rows that depend on
  them
- An aggregate in a subquery that only uses columns of the outer query, such as `(SELECT max(o.x) FROM t)`
- `ANY` and `ALL` with an array; comparing several columns at once, as in `(a, b) IN (...)`
- `ANY` and `ALL` with an array
- Some subqueries need the rows of the outer query twice. They give an error if its tables come from a subquery with
  `LIMIT`, with a sum or average of `real` or `double precision`, or with a window function such as `row_number` whose
  result depends on the order of ties

## Differences from PostgreSQL

- A subquery that returns too many rows is an error in more cases, because PostgreSQL skips some that cannot
  change the result.
- A subquery in `FROM` needs a name, as in the SQL standard. PostgreSQL has not required one since version 16.
