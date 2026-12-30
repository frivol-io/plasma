# INSERT INTO

```text
INSERT INTO name [(column, ...)] VALUES (row), ...
INSERT INTO name [(column, ...)] query
```

`INSERT INTO name ...` appends rows to a table of the session. The source is `VALUES (row), ...` or any
[query](select.md), such as `SELECT ...` or a query in parentheses. The source's columns map by position to
the column list — or to all columns of the table, in their order, when there is no list — and a column left
out gets NULL. Each value is converted to its column's type with an assignment cast; a value that cannot be
converted is an error:

```sql
INSERT INTO items VALUES (5, 'e', 3);
INSERT INTO items (id, kind) VALUES (6, 'f');
INSERT INTO items SELECT id + 10, kind, price FROM items WHERE price > 6;
```

The table can hold its rows in memory or in a file. Appending to a file-backed table reads the file, appends
the rows and writes the file back: a [Parquet](../formats/parquet.md) table from
[`CREATE TABLE AS`](create-table-as.md) is rewritten as Parquet, a [CSV](../formats/csv.md) file as CSV.
After the statement, the new rows are part of the table, in the same session and in later sessions that open
the same directory.

`INSERT INTO` never overwrites or merges existing rows, and it targets a table, not a [view](views.md).

:::{note}
Status: inserting runs on an engine session, which keeps its tables and data directory.
`pm.sql` has no session yet, so from Python this statement is refused:

```{doctest}
>>> import plasma as pm
>>> pm.sql("INSERT INTO t VALUES (1)")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: INSERT INTO adds rows to a table and returns no rows; run it as a statement on a session, not as a query
```
:::

## Differences from PostgreSQL

- No `DEFAULT VALUES`, `ON CONFLICT` or `RETURNING`; rows are only appended, and a `SELECT` after the
  `INSERT` shows them.
- No `UPDATE` or `DELETE`; to replace a table, drop its file and run `CREATE TABLE AS` again.
- The column list is positional: `INSERT INTO t (b, a) VALUES (1, 2)` puts `1` in `b` and `2` in `a`.
