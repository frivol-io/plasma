# INSERT INTO

```text
INSERT INTO name [(column, ...)] VALUES (row), ...
INSERT INTO name [(column, ...)] query
```

`INSERT INTO name ...` adds rows to a table of the session. The rows come from `VALUES (row), ...` or any
[query](select.md).

- With a column list, the values go to those columns, in that order. The other columns get NULL.
- Without a list, the values go to all columns of the table, in order.
- Each value is converted to the type of its column. If that is not possible, you get an error.

```sql
INSERT INTO items VALUES (5, 'e', 3);
INSERT INTO items (id, kind) VALUES (6, 'f');
INSERT INTO items
SELECT id + 10, kind, price
FROM items
WHERE price > 6;
```

If the table is a file, Plasma reads the whole file, adds the rows and writes the file again in the same
format: [Parquet](../formats/parquet.md) for a table from [`CREATE TABLE AS`](create-table-as.md), or
[CSV](../formats/csv.md). Later sessions that open the same directory see the new rows too.

`INSERT INTO` never overwrites or merges existing rows, and it targets a table, not a [view](views.md).

:::{note}
This does not work from Python yet. It needs an engine session, which `pm.sql` does not have. See
[what to use instead](../user-guide/statements.md#what-to-use-instead).

```{doctest}
>>> import plasma as pm
>>> pm.sql("INSERT INTO t VALUES (1)")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: INSERT INTO adds rows to a
    table and returns no rows; run it as a statement on a session,
    not as a query
```
:::

## Differences from PostgreSQL

- No `DEFAULT VALUES`, `ON CONFLICT` or `RETURNING`; rows are only appended, and a `SELECT` after the
  `INSERT` shows them.
- No `UPDATE` or `DELETE`; to replace a table, use [`CREATE OR REPLACE TABLE`](create-table-as.md#replacing-a-table).
- The column list is positional: `INSERT INTO t (b, a) VALUES (1, 2)` puts `1` in `b` and `2` in `a`.
