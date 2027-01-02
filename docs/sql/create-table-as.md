# CREATE TABLE AS

```text
CREATE [OR REPLACE] TABLE name AS query
```

`CREATE TABLE name AS query` runs the query and writes its rows to a new table. The table has the columns of
the query, with the same types.

The table is a [Parquet](../formats/parquet.md) file `<name>.parquet` in the data directory of the session.
You can use it in the same session, and in later sessions that open the same directory:

```sql
CREATE TABLE report AS
SELECT kind, sum(price) AS total
FROM items
WHERE price > 4
GROUP BY kind
ORDER BY kind;

SELECT * FROM report;
```

The name may be qualified, `CREATE TABLE sales.report AS ...`, and the file is named after the last
part. So `sales.report` and `hr.report` cannot exist together, and a name cannot have a `/` or `\`.
Creating a table whose name is already a table, a view or a file in the data directory is an
error. To remove a table, use [`DROP TABLE`](drop-table.md). The query is any [query](select.md), including one that reads [views](views.md).

## Replacing a table

`CREATE OR REPLACE TABLE` also works if the table exists, and then takes its place. The query can read the
table that it replaces:

```sql
CREATE OR REPLACE TABLE report AS
SELECT * FROM report
WHERE total > 100;
```

The old table stays as it was until the new file is complete, so nothing is lost if the query fails. If a
[view](views.md) reads the table, the new table must have the same columns, with the same types. Otherwise it is an
error, and you have to drop the view first. A view cannot be replaced by a table.

:::{note}
This does not work from Python yet. It needs an engine session, which `pm.sql` does not have. See
[what to use instead](../user-guide/statements.md#what-to-use-instead).

```{doctest}
>>> import plasma as pm
>>> pm.sql("CREATE TABLE report AS SELECT 1 AS x")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: CREATE TABLE AS writes a
    file and returns no rows; run it as a statement on a session,
    not as a query
```
:::

## Differences from PostgreSQL

- There is no column list: `CREATE TABLE t (a INTEGER)` is an error; the columns come from the query.
- There is no `WITH NO DATA`; the query always runs and its rows are written.
- There is no `IF NOT EXISTS`; an existing name is an error.
- `OR REPLACE` is an addition, as in DuckDB.
- There is no `TABLESPACE`, `UNLOGGED` or `TEMPORARY`; the table is always a Parquet file in the
  session's data directory.
