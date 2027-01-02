# Views

```text
CREATE [OR REPLACE] VIEW name [(column, ...)] AS query
DROP VIEW [IF EXISTS] name [, ...]
```

A view stores a query under a name, so that later statements can use it like a table. Every reference
inlines the query's plan, so a view is a name for a query, not a copy of its rows: when the table
changes, the view sees the new rows.

:::{note}
This does not work from Python yet. It needs an engine session, which `pm.sql` does not have. See
[what to use instead](../user-guide/statements.md#what-to-use-instead).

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

`CREATE VIEW name AS query` checks the query against the tables and views of the session and stores its
plan under `name`. The view's columns are the query's columns; an optional list renames the first ones,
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

A `WITH` name shadows a view of the same name in that query only. `CREATE OR REPLACE VIEW` changes an
existing view; it cannot replace a table. Creating a view whose name is already a view or a table is an
error.

## DROP VIEW

`DROP VIEW name, ...` removes views. `IF EXISTS` makes a missing name no error. Dropping a name that is
a table is an error, and `CASCADE` is not supported yet, because a view that reads a dropped view keeps
its plan and fails when it runs.

```sql
DROP VIEW IF EXISTS expensive, totals;
```

## Differences from PostgreSQL

- Views are checked when they are created, and a view that later loses a table it reads fails when it
  runs; PostgreSQL also re-checks at query time.
- `CREATE MATERIALIZED VIEW` does not exist; every view is lazy.
- `DROP VIEW ... CASCADE` is not supported yet. [`DROP TABLE ... CASCADE`](drop-table.md) drops the views that
  read the table.
