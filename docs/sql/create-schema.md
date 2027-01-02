# CREATE SCHEMA and DROP SCHEMA

```text
CREATE SCHEMA [IF NOT EXISTS] name
DROP SCHEMA [IF EXISTS] name [, ...] [CASCADE | RESTRICT]
```

A schema groups tables and views. Two schemas can each have a table with the same name:

```sql
CREATE SCHEMA sales;
CREATE SCHEMA hr;
CREATE TABLE sales.report AS SELECT 1 AS x;
CREATE TABLE hr.report AS SELECT 2 AS x;

SELECT s.x, h.x
FROM sales.report AS s, hr.report AS h;
```

The schema `public` is always there. A name without a schema is in `public`, so `report` and `public.report`
are the same table. Plasma does not look in the other schemas for it.

Make the schema before you put a table or view in it. Otherwise it is an error.

## DROP SCHEMA

`DROP SCHEMA` removes schemas that are empty. `CASCADE` also removes the tables and views in them, and the views in
other schemas that read those:

```sql
DROP SCHEMA hr CASCADE;
```

If one of the schemas is missing or not empty, it is an error and nothing is dropped. `IF EXISTS` skips the schemas that
do not exist. `public` cannot be dropped.

There is no undo, because Plasma has no transactions.

## Files

A schema is a folder in the [data directory](../user-guide/connections.md#the-data-directory), with an empty file
`.plasma-schema` in it. Plasma leaves folders without that file alone: they are not schemas, and a schema cannot get
the name of one. `DROP SCHEMA` refuses a folder that has other files than those of tables and views.

:::{note}
Run it on a [connection](../user-guide/connections.md). `pm.sql` refuses it, because it keeps no tables.
:::

## Differences from PostgreSQL

- There is no `search_path`, `AUTHORIZATION` or `ALTER SCHEMA`.
- `CREATE SCHEMA` cannot make tables in the same statement.
- `DROP SCHEMA public` is an error.
