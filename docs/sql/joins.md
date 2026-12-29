# Joins

:::{note}
Status: Plasma parses the joins described here but cannot run them yet.
:::

```text
table [INNER] JOIN table condition
table {LEFT | RIGHT | FULL} [OUTER] JOIN table condition
table NATURAL [INNER | {LEFT | RIGHT | FULL} [OUTER]] JOIN table
table CROSS JOIN table
table, table
```

where `condition` is one of:

```text
ON expression
USING (column [, ...]) [AS alias]
```

| Join | Rows |
|---|---|
| `INNER` | Pairs of rows that meet the condition. `JOIN` alone means this |
| `LEFT` | The inner join, plus each left row without a match, with nulls for the right columns |
| `RIGHT` | The inner join, plus each right row without a match, with nulls for the left columns |
| `FULL` | The inner join, plus the unmatched rows of both sides |
| `CROSS`, or a comma | Every pair of rows |

## Conditions

`INNER`, `LEFT`, `RIGHT` and `FULL` joins need `ON` or `USING`. `CROSS` and `NATURAL` joins take neither.

`USING (a, b)` means that `a` and `b` are equal on both sides, and each appears once in the result.
`AS alias` names the pair of joined columns, so that `alias.a` refers to them. `NATURAL` is `USING` with
every column name that both sides share.

```sql
SELECT o.o_orderkey, c.c_name
FROM orders AS o
LEFT JOIN customer AS c ON o.o_custkey = c.c_custkey
WHERE o.o_totalprice > 1000;
```

## Grouping

Joins group from the left: `a JOIN b ON x JOIN c ON y` is `(a JOIN b ON x) JOIN c ON y`. Parentheses
change that, and an alias after them names the joined result:

```sql
SELECT *
FROM a
LEFT JOIN (b JOIN c USING (id)) AS bc ON a.id = bc.id;
```

Each condition belongs to the nearest join before it that has none, so `a JOIN b JOIN c ON x ON y` is
`a JOIN (b JOIN c ON x) ON y`.

A comma groups last: `a, b JOIN c ON x` is `a CROSS JOIN (b JOIN c ON x)`, so `x` cannot use the columns
of `a`.

Parentheses must hold a join: `FROM (a)` is an error, and so is `FROM (a, b)`.

Joins can nest 250 levels deep, counting parentheses and joins that still wait for their condition. A
chain that groups from the left can be any length. The tables of one `FROM` can have 200,000 columns
together, and `USING` or `NATURAL FULL JOIN` can merge one column of at most 100 tables.

## Not supported yet

`JOIN LATERAL (query) s ON ...` and `LEFT JOIN LATERAL ...` work: the subquery reads the columns of the
left side, as in PostgreSQL. A `LATERAL` subquery cannot be the right side of a `RIGHT` or `FULL JOIN`.
Table functions other than `generate_series` give an error that names the feature.
