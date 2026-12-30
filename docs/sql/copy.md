# COPY

```text
COPY name [(column, ...)] TO 'file' [WITH (option, ...)]
COPY name [(column, ...)] FROM 'file' [WITH (option, ...)]
COPY (query) TO 'file' [WITH (option, ...)]
```

`COPY` moves rows between a table — or any [query](select.md) in parentheses — and a local file. `TO`
writes the file, overwriting it; `FROM` reads the file and appends its rows to the table, like
[`INSERT INTO`](insert.md). A column list after the table name names the columns to write or to fill, in
order; the rest of the table's columns get NULL on `FROM`.

The file format is `FORMAT PARQUET` or `FORMAT CSV`, and without `FORMAT` the path decides: a path ending in
`.parquet` is Parquet, anything else is CSV. The CSV options are `HEADER` (or `HEADER TRUE` / `HEADER
FALSE`), `DELIMITER 'c'`, `QUOTE 'c'` and `NULL 'text'`; they apply to reading and writing:

```sql
COPY items TO 'items.csv';
COPY items TO 'backup.parquet' WITH (FORMAT PARQUET);
COPY (SELECT kind, sum(price) AS total FROM items GROUP BY kind) TO 'totals.csv' WITH (HEADER, DELIMITER ';');
COPY items FROM 'more.csv' WITH (FORMAT CSV, HEADER, NULL 'N/A');
COPY items FROM 'backup.dat' WITH (FORMAT PARQUET);
```

`STDIN`, `STDOUT` and `PROGRAM` are not supported; Plasma copies between tables and local files.

:::{note}
Status: copying runs on an engine session, which keeps its tables. `pm.sql` has no session yet, so from
Python this statement is refused:

```{doctest}
>>> import plasma as pm
>>> pm.sql("COPY t TO 'out.csv'")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: COPY moves rows between a table and a file and returns no rows; run it as a statement on a session, not as a query
```
:::

## Differences from PostgreSQL

- Only local files in CSV or Parquet format; no `STDIN`, `STDOUT`, `PROGRAM`, `BINARY`, `ENCODING`,
  `ESCAPE` or `FORCE_QUOTE`.
- `COPY (query) FROM 'file'` is not valid; to read a file into a table, name the table.
- `COPY view TO 'file'` is not valid; write `COPY (SELECT * FROM view) TO 'file'`.
- `TO` always overwrites the file; there is no `ON_ERROR` or free-form options list without `WITH` beyond
  the space-separated forms shown above.
