# CREATE TABLE AS

```text
CREATE TABLE name AS query
```

`CREATE TABLE name AS query` runs the query and writes its rows to a new table: a local
[Parquet](../formats/parquet.md) file `<name>.parquet` in the data directory of the session. The new
table's columns are the query's columns, with their types and nullability. After the statement, the
table can be read like any other table, in the same session and in later sessions that open the same
directory:

```sql
CREATE TABLE report AS
  SELECT kind, sum(price) AS total FROM items WHERE price > 4 GROUP BY kind ORDER BY kind;

SELECT * FROM report;
```

The name may be qualified, `CREATE TABLE sales.report AS ...`, and the file is named after the last
part. Creating a table whose name is already a table, a view or a file in the data directory is an
error. The query is any [query](select.md), including one that reads [views](views.md).

:::{note}
Status: the table is written by an engine session, which runs one statement at a time and keeps its
directory. `pm.sql` has no session yet, so from Python this statement is refused:

```{doctest}
>>> import plasma as pm
>>> pm.sql("CREATE TABLE report AS SELECT 1 AS x")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: CREATE TABLE AS writes a file and returns no rows; run it as a statement on a session, not as a query
```
:::

## Differences from PostgreSQL

- There is no column list: `CREATE TABLE t (a INTEGER)` is an error; the columns come from the query.
- There is no `WITH NO DATA`; the query always runs and its rows are written.
- There is no `IF NOT EXISTS` and no `OR REPLACE`; an existing name is an error.
- There is no `TABLESPACE`, `UNLOGGED` or `TEMPORARY`; the table is always a Parquet file in the
  session's data directory.
