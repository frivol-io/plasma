# ALTER TABLE and ALTER VIEW

```text
ALTER TABLE name RENAME TO new_name
ALTER VIEW name RENAME TO new_name
```

Gives a table or view another name:

```sql
CREATE TABLE sales.report_new AS SELECT 1 AS x;
ALTER TABLE sales.report_new RENAME TO report;
```

The table or view stays in its schema, so write the new name without one. Its file gets the new name too. A file that you
gave to the session from another folder keeps its name.

It is an error if:

- the new name is already a table or view
- a [view](views.md) reads the table or view, because its query has the old name. Drop that view first, and make it
  again after the change

:::{note}
Run it on a [connection](../user-guide/connections.md). `pm.sql` refuses it, because it keeps no tables.
:::

## Differences from PostgreSQL

- Renaming is the only change that `ALTER` can make.
- In PostgreSQL, a view keeps reading a table that gets another name.
- `ALTER TABLE` does not rename views.
