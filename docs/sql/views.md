# Views

```text
CREATE [OR REPLACE] VIEW name [(column, ...)] AS query
DROP VIEW [IF EXISTS] name [, ...] [CASCADE | RESTRICT]
```

A view stores a query under a name, so that later statements can use it like a table. It has no rows of its own: when
its tables change, the view has the new rows.

A view is saved in the [data directory](../user-guide/connections.md#the-data-directory), so it is there again the
next time you open it.

:::{note}
Run it on a [connection](../user-guide/connections.md). `pm.sql` refuses it, because it keeps no tables:

```{doctest}
>>> import plasma as pm
>>> pm.sql("CREATE VIEW v AS SELECT 1 AS x")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: CREATE VIEW stores a query
    under a name and returns no rows; run it as a statement on a
    session, not as a query
```
:::

## CREATE VIEW

`CREATE VIEW name AS query` checks the query against the tables and views of the session and saves it. The view's columns are the query's columns; an optional list renames the first ones,
as in a [common table expression](common-table-expressions.md):

```sql
CREATE VIEW expensive AS
SELECT id, price
FROM items
WHERE price > 100;
CREATE VIEW totals (kind, total) AS
SELECT kind, sum(price)
FROM items
GROUP BY kind;
```

A view can read other views and tables, including views defined earlier. A view cannot read itself:

```sql
CREATE VIEW v AS SELECT * FROM v;  -- error: table v does not exist
```

A `WITH` name shadows a view of the same name in that query only. Functions such as `now()` give the time of the
statement that reads the view.

`CREATE OR REPLACE VIEW` changes an existing view. It is an error if another view reads it and would stop working, for
example because a column is gone. It cannot replace a table. Creating a view whose name is already a view or a table is an
error.

## DROP VIEW

`DROP VIEW name, ...` removes views. If one of the names is not a view, it is an error and nothing is dropped.
`IF EXISTS` skips the names that do not exist:

```sql
DROP VIEW IF EXISTS expensive, totals;
```

If another view reads the view, it is an error too. `CASCADE` drops those views as well. `RESTRICT` is the default:

```sql
DROP VIEW expensive CASCADE;
```

To give a view another name, use [`ALTER VIEW`](alter-table.md).

## A view that cannot be read

A view can lose a table that it reads, for example if you delete a file by hand. Plasma keeps the view and says what is
missing when you read it. It works again when the table is back.

## Differences from PostgreSQL

- Plasma saves the text of the query, not its columns. `SELECT *` has the columns that the table has when you read the
  view. In PostgreSQL it has the columns from when you made the view.
- `CREATE MATERIALIZED VIEW` does not exist; every view is lazy.
- `CREATE OR REPLACE VIEW` can change or remove columns. PostgreSQL only lets you add columns at the end.
