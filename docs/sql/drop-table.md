# DROP TABLE

```text
DROP TABLE [IF EXISTS] name [, ...] [CASCADE | RESTRICT]
```

`DROP TABLE` removes tables with their rows. The name is then free again:

```sql
CREATE TABLE report AS SELECT 1 AS x;
DROP TABLE report;
```

If one of the names is not a table, it is an error and nothing is dropped. `IF EXISTS` skips the tables
that do not exist:

```sql
DROP TABLE IF EXISTS report, old_report;
```

If a [view](views.md) reads the table, it is an error too. `CASCADE` drops those views together with the
table. `RESTRICT` is the default:

```sql
DROP TABLE report CASCADE;
```

## What happens to the file

| The table is | `DROP TABLE` |
|---|---|
| a file in the data directory with the name of the table, such as one from [`CREATE TABLE AS`](create-table-as.md) | deletes the file, also if an earlier session made it |
| any other file that you gave to the session under a name | forgets the table and keeps the file |
| in memory | forgets the table |

There is no undo, because Plasma has no transactions.

:::{note}
This does not work from `pm.sql`. Run the statement in a script, with
[`pm.run_script`](../user-guide/statements.md#what-to-use-instead).

```{doctest}
>>> import plasma as pm
>>> pm.sql("DROP TABLE report")
Traceback (most recent call last):
  ...
plasma._sql.SqlError: syntax error: DROP TABLE removes a table
    and returns no rows; run it as a statement on a session, not as
    a query
```
:::

## Differences from PostgreSQL

- `CASCADE` only drops views, because nothing else can depend on a table.
- With `IF EXISTS`, PostgreSQL also gives a notice about the tables that do not exist.
