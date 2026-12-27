# Subqueries

:::{note}
Status: Plasma parses, checks and plans subqueries but cannot run SQL yet.
:::

A subquery is a `SELECT` in parentheses inside another statement. It can have every clause that
[SELECT](select.md) describes, including `UNION`, `ORDER BY` and `LIMIT`. Subqueries can nest 50 levels deep.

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

## Not supported yet

Subqueries in expressions, such as `x IN (SELECT ...)`, `EXISTS` and `(SELECT max(x) FROM t)`, give an error.

## Differences from PostgreSQL

- A subquery in `FROM` needs a name, as in the SQL standard. PostgreSQL has not required one since version 16.
