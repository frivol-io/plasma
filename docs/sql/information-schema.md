# information_schema

The schema `information_schema` has four tables that say which schemas, tables, views and columns there are. Read them
like any other table:

```{testsetup}
import tempfile
tmp = tempfile.TemporaryDirectory()
data = tmp.name
```

```{doctest}
>>> import plasma as pm
>>> con = pm.connect(data)
>>> rows = con.sql("CREATE TABLE items AS SELECT 1 AS id, 'a' AS kind")
>>> rows = con.sql("CREATE VIEW kinds AS SELECT kind FROM items")
>>> con.sql("""
...     SELECT table_name, column_name, data_type
...     FROM information_schema.columns
...     WHERE table_schema = 'public'
...     ORDER BY table_name, ordinal_position
... """).to_arrow().to_pylist()
[{'table_name': 'items', 'column_name': 'id', 'data_type': 'integer'},
 {'table_name': 'items', 'column_name': 'kind', 'data_type': 'text'},
 {'table_name': 'kinds', 'column_name': 'kind', 'data_type': 'text'}]
>>> con.close()
```

```{testcleanup}
tmp.cleanup()
```

Always write `information_schema.` before the name.

## Tables

`information_schema.schemata` has one row for each schema:

| Column | Value |
|---|---|
| `catalog_name` | `plasma` |
| `schema_name` | The name of the schema |

`information_schema.tables` has one row for each table and view:

| Column | Value |
|---|---|
| `table_catalog`, `table_schema`, `table_name` | The full name. The catalog is always `plasma` |
| `table_type` | `BASE TABLE` or `VIEW` |

`information_schema.views` has one row for each view:

| Column | Value |
|---|---|
| `table_catalog`, `table_schema`, `table_name` | The full name |
| `view_definition` | The query of the view. Plasma writes it again, so spaces and comments differ from yours |

`information_schema.columns` has one row for each column of a table or view:

| Column | Value |
|---|---|
| `table_catalog`, `table_schema`, `table_name` | The full name of the table or view |
| `column_name` | The name of the column |
| `ordinal_position` | Its position. The first column is 1 |
| `is_nullable` | `YES` or `NO` |
| `data_type` | The type, with the name that [`CAST`](cast.md) takes, such as `decimal(10, 2)` |
| `numeric_precision`, `numeric_scale` | The number of digits, and how many of them are after the decimal point |
| `numeric_precision_radix` | 10 if the precision counts decimal digits, 2 if it counts bits |
| `datetime_precision` | The number of digits of a second, for dates, times and intervals |

A column that does not apply is `NULL`. A view that cannot be read, because its table is gone, has no rows in `columns`.

Plasma fills these tables. You cannot write to them, or make anything else in `information_schema`.

:::{note}
Use a [connection](../user-guide/connections.md). `pm.sql` has no `information_schema`, because it keeps no tables.
:::

## Differences from PostgreSQL

- There are only these tables and columns.
- `information_schema` does not list itself.
- `data_type` includes the precision: `decimal(10, 2)`, not `numeric`.
- A time zone is not in `data_type`. It says `timestamp(6) with time zone` for every zone.
